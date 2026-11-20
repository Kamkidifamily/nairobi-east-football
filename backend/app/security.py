import os
from datetime import datetime, timedelta, timezone
from jose import jwt, JWTError
from passlib.context import CryptContext
from fastapi import Depends, HTTPException
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session
from .database import get_db
from .models import AdminUser

SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-this-secret")
ALGORITHM = "HS256"
pwd = CryptContext(schemes=["bcrypt"], deprecated="auto")
oauth = OAuth2PasswordBearer(tokenUrl="/api/auth/login")
def hash_password(value: str) -> str: return pwd.hash(value)
def verify_password(value: str, hashed: str) -> bool: return pwd.verify(value, hashed)
def make_token(email: str) -> str:
    return jwt.encode({"sub": email, "exp": datetime.now(timezone.utc) + timedelta(hours=10)}, SECRET_KEY, algorithm=ALGORITHM)
def current_admin(token: str = Depends(oauth), db: Session = Depends(get_db)):
    try: email = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM]).get("sub")
    except JWTError: raise HTTPException(401, "Invalid or expired session")
    user = db.query(AdminUser).filter_by(email=email, active=True).first()
    if not user: raise HTTPException(401, "Administrator account not found")
    return user
