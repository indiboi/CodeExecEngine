import os
import json
import boto3
from botocore.exceptions import ClientError
from dotenv import load_dotenv

load_dotenv()

sqs = boto3.client(
    'sqs',
    region_name=os.getenv('AWS_DEFAULT_REGION', 'ap-south-1'),
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID'),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY')
)

QUEUE_URL = os.getenv('SQS_QUEUE_URL')
print(f"SQS Queue URL: {QUEUE_URL}")

def send_submission_message(submission_id: int):
    """Send a message to SQS containing submission_id. Returns True on success."""
    message_body = json.dumps({'submission_id': submission_id})
    try:
        response = sqs.send_message(QueueUrl=QUEUE_URL, MessageBody=message_body)
        print(f"Message sent: {response['MessageId']}")
        return True
    except ClientError as e:
        print(f"SQS send error: {e}")
        return False
