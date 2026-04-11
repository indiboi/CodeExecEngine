from sqlalchemy import Column, Integer, String, Text, ForeignKey, DateTime, Enum, Float
from sqlalchemy.sql import func
from app.database import Base
import enum

class SubmissionStatus(str, enum.Enum):
    QUEUED = "Queued"
    EXECUTING = "Executing"
    DONE = "Done"

class SubmissionResult(str, enum.Enum):
    ACCEPTED = "Accepted"
    WRONG_ANSWER = "Wrong Answer"
    TIME_LIMIT_EXCEEDED = "Time Limit Exceeded"
    MEMORY_LIMIT_EXCEEDED = "Memory Limit Exceeded"
    RUNTIME_ERROR = "Runtime Error"
    COMPILATION_ERROR = "Compilation Error"
    INTERNAL_ERROR = "Internal Error"

class Problem(Base):
    __tablename__ = "problems"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, nullable=False)
    time_limit_ms = Column(Integer, nullable=False, default=2000)  
    memory_limit_mb = Column(Integer, nullable=False, default=256)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

class TestCase(Base):
    __tablename__ = "testcases"

    id = Column(Integer, primary_key=True, index=True)
    problem_id = Column(Integer, ForeignKey("problems.id", ondelete="CASCADE"), nullable=False)
    input_data = Column(Text, nullable=False)
    expected_output = Column(Text, nullable=False)
    is_sample = Column(Integer, default=0)  
    order = Column(Integer, default=0)

class Submission(Base):
    __tablename__ = "submissions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(String(255), nullable=False)  
    problem_id = Column(Integer, ForeignKey("problems.id"), nullable=False)
    language = Column(String(50), nullable=False)  
    code = Column(Text, nullable=False)
    status = Column(Enum(SubmissionStatus), default=SubmissionStatus.QUEUED)
    result = Column(Enum(SubmissionResult), nullable=True)
    submitted_at = Column(DateTime(timezone=True), server_default=func.now())
    executed_at = Column(DateTime(timezone=True), nullable=True)
    execution_time_ms = Column(Float, nullable=True)
    memory_used_kb = Column(Float, nullable=True)      
    error_message = Column(Text, nullable=True)        
