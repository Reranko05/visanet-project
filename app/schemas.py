from pydantic import BaseModel, EmailStr, condecimal
from typing import Optional, List
from decimal import Decimal
from datetime import datetime

Money = condecimal(max_digits=18, decimal_places=2)

class UserCreate(BaseModel):
    email: EmailStr
    password: str

class Token(BaseModel):
    access_token: str
    token_type: str
    expires_in: int
    refresh_token: str

class TokenPayLoad(BaseModel):
    sub: int
    exp: int
    jti: Optional[str] = None

class UserOut(BaseModel):
    id: int
    email: EmailStr
    is_admin: bool

    class Config:
        orm_mode = True

class WalletOut(BaseModel):
    balance: Money
    currency: str

    class Config:
        orm_mode = True
    
class MeOut(UserOut):
    user: UserOut
    wallet: WalletOut

class TopUpIn(BaseModel):
    amount: Money

class TransferIn(BaseModel):
    to_email: EmailStr
    amount: Money
    description: Optional[str] = None

class TransactionOut(BaseModel):
    id: int
    tx_type: str
    amount: Money
    currency: str
    from_user_id: Optional[int] = None
    to_user_id: Optional[int] = None
    timestamp: datetime
    description: Optional[str] = None
    flagged: bool
    idempotency_key: Optional[str] = None

    class Config:
        orm_mode = True