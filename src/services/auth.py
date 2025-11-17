"""用戶認證和授權系統"""
from datetime import datetime, timedelta
from typing import Optional

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from passlib.context import CryptContext
from sqlalchemy.orm import Session

from src.database import User, get_db

# 密碼加密上下文
pwd_context = CryptContext(schemes=["argon2"], deprecated="auto")

# HTTP Basic Auth（適合 Swagger UI）
security = HTTPBasic()


# ========== 密碼處理 ==========

def get_password_hash(password: str) -> str:
    """將明文密碼加密"""
    return pwd_context.hash(password)


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """驗證密碼是否正確

    TODO(human): 實作密碼驗證邏輯
    這個函數需要比對用戶輸入的明文密碼和資料庫中的雜湊密碼
    請使用 pwd_context.verify() 來完成驗證

    參數:
        plain_password: 用戶輸入的明文密碼
        hashed_password: 資料庫中儲存的雜湊密碼

    返回:
        bool: 密碼是否匹配
    """
    # TODO(human): 在這裡實作密碼驗證
    return pwd_context.verify(plain_password, hashed_password)


# ========== 用戶認證 ==========

def authenticate_user(db: Session, username: str, password: str) -> Optional[User]:
    """驗證用戶憑證"""
    user = db.query(User).filter(User.username == username).first()
    if not user:
        return None
    if not verify_password(password, user.hashed_password):
        return None
    return user


def get_current_user(
    credentials: HTTPBasicCredentials = Depends(security),
    db: Session = Depends(get_db)
) -> User:
    """依賴注入：獲取當前登入用戶

    在 Swagger UI 中會顯示一個鎖頭圖標，點擊後可以輸入用戶名和密碼
    """
    user = authenticate_user(db, credentials.username, credentials.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用戶名或密碼錯誤",
            headers={"WWW-Authenticate": "Basic"},
        )
    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="用戶已被停用"
        )
    return user


# ========== 可選：註冊新用戶 ==========

def create_user(db: Session, username: str, password: str) -> User:
    """創建新用戶"""
    # 檢查用戶名是否已存在
    existing_user = db.query(User).filter(User.username == username).first()
    if existing_user:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="用戶名已存在"
        )

    # 創建新用戶
    new_user = User(
        username=username,
        hashed_password=get_password_hash(password),
    )
    db.add(new_user)
    db.commit()
    db.refresh(new_user)
    return new_user
