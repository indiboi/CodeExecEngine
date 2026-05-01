from fastapi import FastAPI, Depends, HTTPException, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, desc
from typing import List
import asyncio
from datetime import datetime
import os

from app.database import get_db
from app import models, schemas
from app.sqs import send_submission_message

app = FastAPI(title="Code Execution Engine API")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {"message": "Code Execution Engine API is running"}


# Problem endpoints
@app.post("/problems/", response_model=schemas.ProblemResponse, status_code=status.HTTP_201_CREATED)
async def create_problem(
    problem_data: schemas.ProblemCreateWithTestCases,
    db: AsyncSession = Depends(get_db)
):
    # Create the problem record
    problem = models.Problem(
        title=problem_data.title,
        description=problem_data.description,
        time_limit_ms=problem_data.time_limit_ms,
        memory_limit_mb=problem_data.memory_limit_mb
    )
    db.add(problem)
    await db.flush()  # to get the problem.id

    # Create test cases
    for tc in problem_data.testcases:
        testcase = models.TestCase(
            problem_id=problem.id,
            input_data=tc.input_data,
            expected_output=tc.expected_output,
            is_sample=1 if tc.is_sample else 0,
            order=tc.order
        )
        db.add(testcase)

    await db.commit()
    await db.refresh(problem)

    return problem

# Add this to your FastAPI backend
@app.get("/problems/{problem_id}", response_model=schemas.ProblemResponse)
async def get_problem(
    problem_id: int, 
    db: AsyncSession = Depends(get_db)
):
    problem = await db.get(models.Problem, problem_id)
    if not problem:
        raise HTTPException(status_code=404, detail="Problem not found")
    return problem



# Submission endpoints
@app.post("/submit/", response_model=schemas.SubmissionResponse, status_code=status.HTTP_202_ACCEPTED)
async def submit_solution(
    submission: schemas.SubmissionCreate,
    db: AsyncSession = Depends(get_db)
):
    # Verify problem exists
    problem = await db.get(models.Problem, submission.problem_id)
    if not problem:
        raise HTTPException(status_code=404, detail="Problem not found")

    # Validate language
    allowed_languages = {"python", "c", "cpp", "java"}
    if submission.language not in allowed_languages:
        raise HTTPException(status_code=400, detail=f"Language must be one of {allowed_languages}")

    # Create submission record
    db_submission = models.Submission(
        user_id=submission.user_id,
        problem_id=submission.problem_id,
        language=submission.language,
        code=submission.code,
        status=models.SubmissionStatus.QUEUED
    )
    db.add(db_submission)
    await db.commit()
    await db.refresh(db_submission)

    # Send SQS message (async)
    success = await asyncio.to_thread(send_submission_message, db_submission.id)
    if not success:
        db_submission.status = models.SubmissionStatus.DONE
        db_submission.result = models.SubmissionResult.INTERNAL_ERROR
        db_submission.error_message = "Failed to queue submission"
        await db.commit()
        await db.refresh(db_submission)
    return db_submission

@app.get("/submissions/user/{user_id}", response_model=List[schemas.SubmissionResponse])
async def get_submissions_by_user(
    user_id: str,
    db: AsyncSession = Depends(get_db),
    limit: int = 100,
    offset: int = 0
):
    stmt = select(models.Submission).where(models.Submission.user_id == user_id).order_by(desc(models.Submission.submitted_at)).limit(limit).offset(offset)
    result = await db.execute(stmt)
    submissions = result.scalars().all()
    return submissions

@app.get("/submissions/problem/{problem_id}", response_model=List[schemas.SubmissionResponse])
async def get_submissions_by_problem(
    problem_id: int,
    db: AsyncSession = Depends(get_db),
    limit: int = 100,
    offset: int = 0
):
    stmt = select(models.Submission).where(models.Submission.problem_id == problem_id).order_by(desc(models.Submission.submitted_at)).limit(limit).offset(offset)
    result = await db.execute(stmt)
    submissions = result.scalars().all()
    return submissions

# Get a specific submission by ID
@app.get("/submissions/{submission_id}", response_model=schemas.SubmissionResponse)
async def get_submission(
    submission_id: int,
    db: AsyncSession = Depends(get_db)
):
    submission = await db.get(models.Submission, submission_id)
    if not submission:
        raise HTTPException(status_code=404, detail="Submission not found")
    return submission


app.mount("/ui", StaticFiles(directory="static", html=True), name="static")
