from pydantic import BaseModel, Field
from datetime import datetime
from typing import Optional, List
from app.models import SubmissionStatus, SubmissionResult


class ProblemCreate(BaseModel):
    title: str
    description: str
    time_limit_ms: Optional[int] = 2000
    memory_limit_mb: Optional[int] = 256

class TestCaseCreate(BaseModel):
    input_data: str
    expected_output: str
    is_sample: bool = False
    order: int = 0

class ProblemResponse(BaseModel):
    id: int
    title: str
    description: str
    time_limit_ms: int
    memory_limit_mb: int
    created_at: datetime

    class Config:
        from_attributes = True   


class SubmissionCreate(BaseModel):
    user_id: str
    problem_id: int
    language: str   
    code: str

class SubmissionResponse(BaseModel):
    id: int
    user_id: str
    problem_id: int
    language: str
    status: SubmissionStatus
    result: Optional[SubmissionResult]
    submitted_at: datetime
    executed_at: Optional[datetime]
    execution_time_ms: Optional[float]
    memory_used_kb: Optional[float]
    error_message: Optional[str]

    class Config:
        from_attributes = True


class ProblemCreateWithTestCases(BaseModel):
    title: str
    description: str
    time_limit_ms: Optional[int] = 2000
    memory_limit_mb: Optional[int] = 256
    testcases: List[TestCaseCreate]

class TestCaseResponse(BaseModel):
    id: int
    problem_id: int
    input_data: str
    expected_output: str
    is_sample: bool
    order: int

    class Config:
        from_attributes = True
