from typing import Optional
from uuid import UUID

from pydantic import BaseModel, Field


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=200)


class ContractorIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    email: str = Field(max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    country: str = Field(pattern=r"^[A-Za-z]{2}$")
    payout_currency: str = Field(pattern=r"^[A-Z]{3}$")


class InvoiceIn(BaseModel):
    contractor_id: UUID
    number: str = Field(min_length=1, max_length=64)
    amount: str = Field(pattern=r"^\d{1,15}(\.\d+)?$", description="Plain decimal string, e.g. '1250.50'")
    currency: str = Field(pattern=r"^[A-Z]{3}$")
    description: str = Field(default="", max_length=2000)


class DecisionIn(BaseModel):
    note: Optional[str] = Field(default=None, max_length=500)


class CopilotIn(BaseModel):
    question: str = Field(min_length=3, max_length=1000)
