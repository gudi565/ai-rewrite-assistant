"""热榜接口：读自家缓存库（与上游解耦）。"""
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import HotTopic, User

router = APIRouter(prefix="/api/v1", tags=["hotboard"])


@router.get("/hotboard")
def hotboard(
    tab: str = Query(default="all"),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """50 条榜单（标题+热度+封面+领域标签）；读今日数据，无今日数据回退昨日。"""
    today = datetime.now().strftime("%Y-%m-%d")
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")

    q = db.query(HotTopic).filter(HotTopic.fetched_date.in_([today, yesterday]))
    if tab and tab != "all":
        q = q.filter(HotTopic.tag == tab)
    topics = q.order_by(HotTopic.fetched_date.desc(), HotTopic.hot_value.desc()).limit(50).all()

    updated_at = max((t.fetched_at for t in topics), default=None)
    return {
        "updated_at": updated_at.strftime("%Y-%m-%d %H:%M:%S") if updated_at else "",
        "topics": [
            {
                "cluster_id": t.cluster_id,
                "title": t.title,
                "hot_value": t.hot_value,
                "tag": t.tag,
                "image": t.image_url,
            }
            for t in topics
        ],
    }
