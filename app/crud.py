# app/crud.py
from sqlalchemy.orm import Session
from sqlalchemy import select, update
from decimal import Decimal
from app.utils import quantize_amount
from datetime import datetime

# NOTE: we *do not* import app.models at module import time to avoid import-time
# circular imports / multiple Base issues. Import models inside functions.

def get_user_by_email(db: Session, email: str):
    from app import models
    return db.execute(select(models.User).where(models.User.email == email)).scalar_one_or_none()

def create_user(db: Session, email: str, hashed_password: str, is_admin: bool = False):
    from app import models
    user = models.User(email=email, hashed_password=hashed_password, is_admin=is_admin)
    db.add(user)
    db.flush()  # give user.id
    wallet = models.Wallet(user_id=user.id, balance=Decimal("0.00"))
    db.add(wallet)
    db.commit()
    db.refresh(user)
    return user

def create_refresh_token(db: Session, user_id: int, jti: str, expires_at: datetime):
    from app import models
    rt = models.RefreshToken(user_id=user_id, jti=jti, expires_at=expires_at)
    db.add(rt)
    db.commit()
    return rt

def revoke_refresh_token(db: Session, jti: str):
    from app import models
    db.execute(update(models.RefreshToken).where(models.RefreshToken.jti == jti).values(revoked=True))
    db.commit()

def get_wallet_for_update(db: Session, user_id: int):
    from app import models
    stmt = select(models.Wallet).where(models.Wallet.user_id == user_id).with_for_update()
    return db.execute(stmt).scalar_one()

def record_transaction(db: Session, **kwargs):
    from app import models
    tx = models.Transaction(**kwargs)
    db.add(tx)
    db.flush()
    return tx

def check_idempotency(db: Session, key: str):
    from app import models
    return db.execute(select(models.IdempotencyKey).where(models.IdempotencyKey.key == key)).scalar_one_or_none()

def store_idempotency_key(db: Session, key: str, created_by: int, response_body: str = None):
    from app import models
    ik = models.IdempotencyKey(key=key, created_by=created_by, response_body=response_body)
    db.add(ik)
    db.commit()
    return ik

def get_transactions_for_user(db: Session, user_id: int, limit: int = 100):
    from app import models
    stmt = select(models.Transaction).where(
        (models.Transaction.from_user_id == user_id) | (models.Transaction.to_user_id == user_id)
    ).order_by(models.Transaction.timestamp.desc()).limit(limit)
    return list(db.execute(stmt).scalars().all())

def flag_if_needed(amount: Decimal):
    # simple fraud rule: > 100k INR
    if amount >= Decimal("100000.00"):
        return True
    return False
