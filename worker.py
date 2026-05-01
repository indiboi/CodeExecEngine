#!/usr/bin/env python3
"""
Code Execution Worker for Code Execution Engine.
Processes submissions from SQS, runs code in Docker containers with resource limits.
"""
import os
import sys
import json
import time
import tempfile
from pathlib import Path
from dotenv import load_dotenv
import boto3
import docker
import psycopg2
from psycopg2.extras import RealDictCursor
from contextlib import contextmanager

load_dotenv()

# ------------------------------------------------------------------
# Configuration
# ------------------------------------------------------------------
SQS_QUEUE_URL = os.getenv('SQS_QUEUE_URL')
AWS_REGION = os.getenv('AWS_DEFAULT_REGION', 'us-east-1')
DB_PARAMS = {
    'dbname': os.getenv('RDS_DATABASE', 'codeexec'),
    'user': os.getenv('RDS_USER', 'admin'),
    'password': os.getenv('RDS_PASSWORD'),
    'host': os.getenv('RDS_HOST'),
    'port': os.getenv('RDS_PORT', 5432)
}

print(f"[DEBUG] DB_PARAMS: host={DB_PARAMS['host']}, db={DB_PARAMS['dbname']}, user={DB_PARAMS['user']}")

# Docker client
docker_client = docker.from_env()

# SQS client
sqs = boto3.client(
    'sqs',
    region_name=AWS_REGION,
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY')
)

# Language configurations
LANG_CONFIG = {
    'python': {
        'image': 'python:3.10-slim',
        'cmd': ['python', 'solution.py'],
        'compile_cmd': None,
        'ext': '.py'
    },
    'c': {
        'image': 'gcc:latest',
        'cmd': ['./solution'],
        'compile_cmd': ['gcc', 'solution.c', '-o', 'solution'],
        'ext': '.c'
    },
    'cpp': {
        'image': 'gcc:latest',
        'cmd': ['./solution'],
        'compile_cmd': ['g++', 'solution.cpp', '-o', 'solution'],
        'ext': '.cpp'
    }
}

# ------------------------------------------------------------------
# Database helpers
# ------------------------------------------------------------------
def get_db_connection():
    return psycopg2.connect(**DB_PARAMS, cursor_factory=RealDictCursor)

@contextmanager
def db_connection():
    conn = get_db_connection()
    try:
        yield conn
    finally:
        conn.close()

def fetch_submission(submission_id):
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT s.id, s.user_id, s.problem_id, s.language, s.code,
                       p.time_limit_ms, p.memory_limit_mb
                FROM submissions s
                JOIN problems p ON s.problem_id = p.id
                WHERE s.id = %s
            """, (submission_id,))
            return cur.fetchone()

def fetch_testcases(problem_id):
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, input_data, expected_output, is_sample, "order"
                FROM testcases
                WHERE problem_id = %s
                ORDER BY "order"
            """, (problem_id,))
            return cur.fetchall()

def update_submission_status(submission_id, status, result=None,
                             execution_time_ms=None, memory_used_kb=None,
                             error_message=None):
    with db_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE submissions
                SET status = %s,
                    result = %s,
                    executed_at = NOW(),
                    execution_time_ms = %s,
                    memory_used_kb = %s,
                    error_message = %s
                WHERE id = %s
            """, (status, result, execution_time_ms, memory_used_kb,
                  error_message, submission_id))
            conn.commit()

# ------------------------------------------------------------------
# Docker execution helpers
# ------------------------------------------------------------------
def run_in_container(language, code, input_data, time_limit_ms, memory_limit_mb):
    """
    Run the given code in a Docker container with resource limits.
    Returns (stdout, stderr, exit_code, time_used_ms, memory_used_kb)
    """
    print(f"[DEBUG] run_in_container: language={language}, code_len={len(code)}, input_len={len(input_data)}")
    config = LANG_CONFIG[language]
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)

        # Write source code
        if language == 'python':
            code_file = tmp_path / f'solution{config["ext"]}'
        elif language in ('c', 'cpp'):
            code_file = tmp_path / f'solution{config["ext"]}'
        else:
            raise ValueError(f"Unsupported language: {language}")

        code_file.write_text(code)
        print(f"[DEBUG] Code written to {code_file}")

        # Write input file if present
        if input_data and input_data.strip():
            input_file = tmp_path / 'input.txt'
            input_file.write_text(input_data)
            print(f"[DEBUG] Input written to {input_file}")
        else:
            input_file = None
            print("[DEBUG] No input data provided")

        # ----- Compilation (if needed) -----
        if config['compile_cmd']:
            print(f"[DEBUG] Compiling with command: {config['compile_cmd']}")
            compile_container = docker_client.containers.run(
                config['image'],
                command=config['compile_cmd'],
                volumes={tmpdir: {'bind': '/app', 'mode': 'rw'}},
                working_dir='/app',
                detach=True,
                mem_limit=f"{memory_limit_mb}m",
                nano_cpus=int(0.5 * 1e9),
                network_disabled=True
            )
            print("[DEBUG] Compilation container started")
            result = compile_container.wait()
            exit_code = result['StatusCode']
            print(f"[DEBUG] Compilation finished with exit code {exit_code}")
            logs = compile_container.logs(stdout=True, stderr=True).decode()
            compile_container.remove()
            if exit_code != 0:
                print(f"[DEBUG] Compilation error: {logs}")
                return None, logs, exit_code, 0, 0
            print("[DEBUG] Compilation successful")

        # ----- Run the code with input redirection if needed -----
        # Determine the command to run, using shell redirection if input exists
        if input_file:
            # Use shell to redirect stdin from input.txt
            if language == 'python':
                run_cmd = ['sh', '-c', 'python solution.py < input.txt']
            else:  # c or cpp
                run_cmd = ['sh', '-c', './solution < input.txt']
            print(f"[DEBUG] Running with input redirection: {run_cmd}")
        else:
            run_cmd = config['cmd']
            print(f"[DEBUG] Running without input: {run_cmd}")

        run_container = docker_client.containers.run(
            config['image'],
            command=run_cmd,
            volumes={tmpdir: {'bind': '/app', 'mode': 'ro'}},
            working_dir='/app',
            detach=True,
            mem_limit=f"{memory_limit_mb}m",
            nano_cpus=int(0.5 * 1e9),
            network_disabled=True,
            pids_limit=100
        )
        print("[DEBUG] Run container started")

        # Wait for completion with timeout
        timeout_seconds = time_limit_ms / 1000.0
        print(f"[DEBUG] Waiting for container, timeout={timeout_seconds}s")
        try:
            result = run_container.wait(timeout=timeout_seconds)
            exit_code = result['StatusCode']
            print(f"[DEBUG] Container finished with exit code {exit_code}")
        except docker.errors.APIError as e:
            print(f"[DEBUG] Container timed out or error: {e}")
            run_container.kill()
            run_container.remove()
            return None, "Time Limit Exceeded", -1, time_limit_ms, 0
        except Exception as e:
            print(f"[DEBUG] Unexpected error during wait: {e}")
            run_container.kill()
            run_container.remove()
            return None, f"Error: {e}", -1, 0, 0

        # Capture logs
        stdout = run_container.logs(stdout=True).decode()
        stderr = run_container.logs(stderr=True).decode()
        print(f"[DEBUG] stdout length: {len(stdout)}, stderr length: {len(stderr)}")

        # Get memory usage
        try:
            stats = run_container.stats(stream=False)
            memory_used = stats['memory_stats']['usage'] / 1024  # KB
            print(f"[DEBUG] Memory used: {memory_used:.2f} KB")
        except:
            memory_used = 0
            print("[DEBUG] Could not retrieve memory stats")

        run_container.remove()
        return stdout, stderr, exit_code, time_limit_ms, memory_used

# ------------------------------------------------------------------
# Submission processing
# ------------------------------------------------------------------
def process_submission(submission):
    submission_id = submission['id']
    language = submission['language']
    code = submission['code']
    problem_id = submission['problem_id']
    time_limit_ms = submission['time_limit_ms']
    memory_limit_mb = submission['memory_limit_mb']

    print(f"[DEBUG] process_submission: id={submission_id}, lang={language}, prob={problem_id}")

    if language not in LANG_CONFIG:
        print(f"[DEBUG] Unsupported language: {language}")
        update_submission_status(submission_id, 'DONE', 'INTERNAL_ERROR',
                                 error_message=f"Unsupported language: {language}")
        return

    testcases = fetch_testcases(problem_id)
    print(f"[DEBUG] Fetched {len(testcases)} testcases")
    if not testcases:
        update_submission_status(submission_id, 'DONE', 'INTERNAL_ERROR',
                                 error_message="No testcases found")
        return

    overall_result = 'ACCEPTED'
    execution_time_total = 0
    memory_peak = 0
    error_message = None

    for i, tc in enumerate(testcases):
        print(f"[DEBUG] Running test case {i+1}/{len(testcases)}")
        input_data = tc['input_data']
        expected_output = tc['expected_output'].rstrip('\n')
        print(f"[DEBUG] Expected output: {repr(expected_output)}")

        stdout, stderr, exit_code, time_used, memory_used = run_in_container(
            language, code, input_data, time_limit_ms, memory_limit_mb
        )

        print(f"[DEBUG] Test case result: exit={exit_code}, time={time_used}ms, mem={memory_used:.2f}KB")

        if exit_code != 0:
            if exit_code == -1:
                overall_result = 'TIME_LIMIT_EXCEEDED'
                error_message = stderr if stderr else 'Time limit exceeded'
            else:
                overall_result = 'RUNTIME_ERROR'
                error_message = stderr if stderr else f'Exited with code {exit_code}'
            break

        actual_output = stdout.rstrip('\n')
        print(f"[DEBUG] Actual output: {repr(actual_output)}")
        if actual_output != expected_output:
            overall_result = 'WRONG_ANSWER'
            error_message = f'Expected: {expected_output[:100]}, got: {actual_output[:100]}'
            break

        execution_time_total = max(execution_time_total, time_used)
        memory_peak = max(memory_peak, memory_used)

    print(f"[DEBUG] Final result: {overall_result}")
    update_submission_status(
        submission_id,
        'DONE',
        overall_result,
        execution_time_total,
        memory_peak,
        error_message
    )
    print(f"[DEBUG] Submission {submission_id} updated")

# ------------------------------------------------------------------
# Main worker loop
# ------------------------------------------------------------------
def main():
    print("=== Code Execution Worker Starting ===")
    print(f"[DEBUG] SQS Queue URL: {SQS_QUEUE_URL}")
    print(f"[DEBUG] AWS Region: {AWS_REGION}")
    print(f"[DEBUG] Database: {DB_PARAMS['host']}:{DB_PARAMS['port']}/{DB_PARAMS['dbname']}")

    try:
        with db_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1")
                print("[DEBUG] Database connection successful")
    except Exception as e:
        print(f"[ERROR] Database connection failed: {e}")
        sys.exit(1)

    print("Worker started. Polling SQS...")

    while True:
        try:
            response = sqs.receive_message(
                QueueUrl=SQS_QUEUE_URL,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=20,
                VisibilityTimeout=60
            )
            messages = response.get('Messages', [])
            if messages:
                print(f"[DEBUG] Received {len(messages)} message(s)")
            for message in messages:
                print(f"[DEBUG] Message receipt handle: {message['ReceiptHandle'][:10]}...")
                body = json.loads(message['Body'])
                submission_id = body.get('submission_id')
                if not submission_id:
                    print("[DEBUG] No submission_id in message, deleting")
                    sqs.delete_message(QueueUrl=SQS_QUEUE_URL,
                                       ReceiptHandle=message['ReceiptHandle'])
                    continue

                print(f"[DEBUG] Processing submission {submission_id}")
                submission = fetch_submission(submission_id)
                if not submission:
                    print(f"[DEBUG] Submission {submission_id} not found, deleting message")
                    sqs.delete_message(QueueUrl=SQS_QUEUE_URL,
                                       ReceiptHandle=message['ReceiptHandle'])
                    continue

                print("[DEBUG] Updating status to Executing...")
                update_submission_status(submission_id, 'EXECUTING')
                print("[DEBUG] Status updated to Executing")

                try:
                    process_submission(submission)
                except Exception as e:
                    print(f"[ERROR] Exception in process_submission: {e}")
                    import traceback
                    traceback.print_exc()
                    update_submission_status(submission_id, 'DONE', 'INTERNAL_ERROR',
                                             error_message=str(e))

                sqs.delete_message(QueueUrl=SQS_QUEUE_URL,
                                   ReceiptHandle=message['ReceiptHandle'])
                print(f"[DEBUG] Finished processing submission {submission_id}")

        except KeyboardInterrupt:
            print("\n[DEBUG] Worker interrupted. Shutting down.")
            break
        except Exception as e:
            print(f"[ERROR] Unexpected error in main loop: {e}")
            import traceback
            traceback.print_exc()
            time.sleep(5)

if __name__ == '__main__':
    main()
