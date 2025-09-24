# app/main.py
from fastapi import FastAPI, Depends, HTTPException, status, Request, Header
from fastapi.responses import JSONResponse, HTMLResponse
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.orm import Session
from app.db import init_db
from app import crud, auth, schemas
from app.deps import get_db, get_current_user, require_admin
from decimal import Decimal
from app.utils import quantize_amount
from typing import Optional
from datetime import datetime, timedelta
import os

app = FastAPI(title="Mini VisaNet P2P")

# CORS (for frontend)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def startup():
    init_db()

@app.post("/register", response_model=schemas.UserOut)
def register(payload: schemas.UserCreate, db: Session = Depends(get_db)):
    existing = crud.get_user_by_email(db, payload.email)
    if existing:
        raise HTTPException(status_code=400, detail="Email already registered")
    hashed = auth.hash_password(payload.password)
    is_admin = payload.email.lower() == os.getenv("ADMIN_EMAIL", "admin@example.com").lower()
    user = crud.create_user(db, payload.email, hashed, is_admin=is_admin)
    return user

@app.post("/token", response_model=schemas.Token)
def login(form_data: schemas.UserCreate, db: Session = Depends(get_db)):
    user = crud.get_user_by_email(db, form_data.email)
    if not user or not auth.verify_password(form_data.password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Incorrect email or password")
    access = auth.create_access_token(user.id)
    refresh = auth.create_refresh_token(user.id)
    # store refresh token jti
    payload = auth.decode_token(refresh)
    jti = payload.get("jti")
    expires = datetime.utcfromtimestamp(payload.get("exp"))
    crud.create_refresh_token(db, user.id, jti=jti, expires_at=expires)
    return {"access_token": access, "token_type": "bearer", "expires_in": int(os.getenv("ACCESS_TOKEN_EXPIRES_SECONDS", 300)), "refresh_token": refresh}

@app.post("/token/refresh", response_model=schemas.Token)
def refresh_token(refresh_token: str, db: Session = Depends(get_db)):
    try:
        payload = auth.decode_token(refresh_token)
        user_id = int(payload.get("sub"))
        jti = payload.get("jti")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    # check stored refresh token
    rt = db.query(models.RefreshToken).filter(models.RefreshToken.jti == jti, models.RefreshToken.revoked == False).first()
    if not rt:
        raise HTTPException(status_code=401, detail="Refresh token revoked or unknown")
    # issue new tokens
    access = auth.create_access_token(user_id)
    new_refresh = auth.create_refresh_token(user_id)
    new_payload = auth.decode_token(new_refresh)
    new_jti = new_payload.get("jti")
    expires = datetime.utcfromtimestamp(new_payload.get("exp"))
    crud.create_refresh_token(db, user_id, new_jti, expires)
    # revoke old
    rt.revoked = True
    db.add(rt)
    db.commit()
    return {"access_token": access, "token_type": "bearer", "expires_in": int(os.getenv("ACCESS_TOKEN_EXPIRES_SECONDS", 300)), "refresh_token": new_refresh}

@app.post("/logout")
def logout(refresh_token: str, db: Session = Depends(get_db)):
    try:
        payload = auth.decode_token(refresh_token)
        jti = payload.get("jti")
    except Exception:
        raise HTTPException(status_code=401, detail="Invalid refresh token")
    crud.revoke_refresh_token(db, jti)
    return {"ok": True}

@app.get("/me", response_model=schemas.MeOut)
def me(current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    wallet = db.query(models.Wallet).filter(models.Wallet.user_id == current_user.id).first()
    return {"user": current_user, "wallet": wallet}

# Rate limiting stub (decorator)
def rate_limit_stub():
    def decorator(func):
        async def wrapper(*args, **kwargs):
            # Implement real rate limiting here later (Redis, token-bucket...)
            return await func(*args, **kwargs)
        return wrapper
    return decorator

@app.post("/topup", response_model=schemas.TransactionOut)
def topup(payload: schemas.TopUpIn, current_user=Depends(get_current_user), db: Session = Depends(get_db), idempotency_key: Optional[str] = Header(None)):
    if payload.amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Amount must be positive")
    # idempotency check
    if idempotency_key and crud.check_idempotency(db, idempotency_key):
        raise HTTPException(status_code=409, detail="Duplicate idempotency key")
    amt = quantize_amount(Decimal(payload.amount))
    try:
        with db.begin():
            wallet = crud.get_wallet_for_update(db, current_user.id)
            new_balance = quantize_amount(Decimal(wallet.balance) + amt)
            wallet.balance = new_balance
            flagged = crud.flag_if_needed(amt)
            tx = crud.record_transaction(db,
                tx_type="topup",
                amount=amt,
                currency=wallet.currency,
                from_user_id=None,
                to_user_id=current_user.id,
                description="Top-up",
                flagged=flagged,
                idempotency_key=idempotency_key
            )
            if idempotency_key:
                crud.store_idempotency_key(db, idempotency_key, current_user.id, response_body=str({"tx_id": tx.id}))
        db.refresh(tx)
        return tx
    except Exception as e:
        raise HTTPException(status_code=500, detail="Top-up failed")

@app.post("/transfer", response_model=schemas.TransactionOut)
def transfer(payload: schemas.TransferIn, current_user=Depends(get_current_user), db: Session = Depends(get_db), idempotency_key: Optional[str] = Header(None)):
    if payload.amount <= Decimal("0"):
        raise HTTPException(status_code=400, detail="Amount must be positive")
    if idempotency_key and crud.check_idempotency(db, idempotency_key):
        raise HTTPException(status_code=409, detail="Duplicate idempotency key")

    recipient = crud.get_user_by_email(db, payload.to_email)
    if not recipient:
        raise HTTPException(status_code=404, detail="Recipient not found")
    if recipient.id == current_user.id:
        raise HTTPException(status_code=400, detail="Cannot transfer to self")

    amt = quantize_amount(Decimal(payload.amount))
    try:
        with db.begin():
            # lock both wallets in deterministic order to avoid deadlocks (by user_id)
            ids = sorted([current_user.id, recipient.id])
            wallets = {}
            for uid in ids:
                wallets[uid] = crud.get_wallet_for_update(db, uid)
            sender_wallet = wallets[current_user.id]
            recipient_wallet = wallets[recipient.id]
            if Decimal(sender_wallet.balance) < amt:
                raise HTTPException(status_code=400, detail="Insufficient funds")
            sender_wallet.balance = quantize_amount(Decimal(sender_wallet.balance) - amt)
            recipient_wallet.balance = quantize_amount(Decimal(recipient_wallet.balance) + amt)
            flagged = crud.flag_if_needed(amt)
            # debit transaction
            tx_debit = crud.record_transaction(db,
                tx_type="transfer_debit",
                amount=amt,
                currency=sender_wallet.currency,
                from_user_id=current_user.id,
                to_user_id=recipient.id,
                description=payload.description,
                flagged=flagged,
                idempotency_key=idempotency_key
            )
            # credit transaction
            tx_credit = crud.record_transaction(db,
                tx_type="transfer_credit",
                amount=amt,
                currency=recipient_wallet.currency,
                from_user_id=current_user.id,
                to_user_id=recipient.id,
                description=payload.description,
                flagged=flagged,
                idempotency_key=idempotency_key
            )
            if idempotency_key:
                crud.store_idempotency_key(db, idempotency_key, current_user.id, response_body=str({"debit": tx_debit.id, "credit": tx_credit.id}))
        db.refresh(tx_debit)
        return tx_debit
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(status_code=500, detail="Transfer failed")

@app.get("/transactions", response_model=list[schemas.TransactionOut])
def transactions(limit: int = 100, current_user=Depends(get_current_user), db: Session = Depends(get_db)):
    txs = crud.get_transactions_for_user(db, current_user.id, limit=limit)
    return txs

@app.get("/admin/flags")
def admin_flags(current_user=Depends(require_admin), db: Session = Depends(get_db)):
    # list flagged transactions
    stmt = db.query(models.Transaction).filter(models.Transaction.flagged == True).order_by(models.Transaction.timestamp.desc()).limit(500)
    return {"flags": [t for t in stmt.all()]}
