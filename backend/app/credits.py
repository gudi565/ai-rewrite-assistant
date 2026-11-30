"""积分账本：唯一入账/扣减出口。所有余额变动必须走这里并记流水。"""
from sqlalchemy import update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models import CreditLedger, User


class InsufficientCredits(Exception):
    pass


class DuplicateLedgerEntry(Exception):
    """同 (user_id, biz_type, ref_id) 流水已存在，幂等拦截。"""

    pass


def apply_ledger(
    db: Session,
    user: User,
    delta: int,
    biz_type: str,
    ref_id: str,
    remark: str = "",
) -> int:
    """原子地变更余额并写流水，返回新余额。

    - 余额更新用单条 UPDATE ... WHERE credits_balance + delta >= 0，
      并发下既不会丢更新也不会扣成负数（SQLite/MySQL 通吃，无 FOR UPDATE 依赖）
    - (user_id, biz_type, ref_id) 唯一约束保证同笔业务不重复入账；
      撞约束时抛 DuplicateLedgerEntry，调用方决定回滚或忽略
    - ref_id 必填：多笔型业务（consume/refund 等）必须传唯一业务号
    """
    stmt = (
        update(User)
        .where(User.id == user.id, User.credits_balance + delta >= 0)
        .values(credits_balance=User.credits_balance + delta)
    )
    result = db.execute(stmt)
    if result.rowcount == 0:
        raise InsufficientCredits()

    db.refresh(user)  # 取 DB 真实余额作为流水 balance_after
    entry = CreditLedger(
        user_id=user.id,
        delta=delta,
        balance_after=user.credits_balance,
        biz_type=biz_type,
        ref_id=ref_id,
        remark=remark,
    )
    db.add(entry)
    try:
        db.flush()
    except IntegrityError as e:
        raise DuplicateLedgerEntry(str(e.orig)) from e
    return user.credits_balance


def safe_gift(db: Session, user: User, amount: int) -> bool:
    """注册赠送：SAVEPOINT 内入账，撞唯一约束只回滚保存点，重复调用只入账一次。"""
    try:
        with db.begin_nested():
            apply_ledger(db, user, amount, biz_type="free_gift", ref_id=f"register:{user.id}")
            user.free_left = amount
        return True
    except (IntegrityError, DuplicateLedgerEntry):
        return False
