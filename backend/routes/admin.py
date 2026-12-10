"""
Admin Portal API routes for analytics, user management, and coupon generation.
"""

import uuid
import json
import secrets
import logging
from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from fastapi import APIRouter, HTTPException, Depends, Header
from pydantic import BaseModel, Field, ConfigDict

from db import execute_query, fetch_one, fetch_all
from routes.auth import get_current_user_from_token, UserResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/admin", tags=["admin"])


# ── Admin Auth Guard ────────────────────────────────────────────────────────

def require_admin_user(current_user: UserResponse = Depends(get_current_user_from_token)) -> UserResponse:
    """
    Guard function verifying user has admin privileges based on DB role.
    """
    if current_user.role == 'admin':
        return current_user
    raise HTTPException(status_code=403, detail="Access denied. Admin privileges required.")


# ── Pydantic Request & Response Schemas ─────────────────────────────────────

class UserUpdateRequest(BaseModel):
    plan: Optional[str] = None
    role: Optional[str] = None
    usage_count: Optional[int] = None

class AdminUpdateCredentialsRequest(BaseModel):
    name: Optional[str] = None
    email: Optional[str] = None
    new_password: Optional[str] = None
    current_password: Optional[str] = None

class GenerateCouponRequest(BaseModel):
    plan: str = Field(..., description="Target plan: plus, pro, or enterprise")
    prefix: str = Field("CLOAK", description="Coupon code prefix")
    quantity: int = Field(1, ge=1, le=50, description="Number of coupons to generate")
    max_uses: int = Field(1, ge=1, description="Max uses per coupon")
    expires_at: Optional[str] = Field(None, description="Optional expiry date/datetime (YYYY-MM-DD or ISO)")
    expires_in_days: Optional[int] = Field(None, ge=1, le=3650, description="Optional days until expiry")

class CouponItem(BaseModel):
    code: str
    plan: str
    max_uses: int
    used_count: int
    is_redeemed: bool
    is_expired: bool = False
    status: str = "active"
    redeemed_by: Optional[str] = None
    redeemed_at: Optional[str] = None
    expires_at: Optional[str] = None
    created_at: str

class SeoSettingsUpdateRequest(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    page_name: Optional[str] = None
    meta_title: Optional[str] = None
    meta_description: Optional[str] = None
    keywords: Optional[str] = None
    h1_title: Optional[str] = None
    h2_subtitle: Optional[str] = None
    canonical_url: Optional[str] = None
    robots_index: Optional[str] = None
    og_title: Optional[str] = None
    og_description: Optional[str] = None
    og_image: Optional[str] = None
    og_type: Optional[str] = None
    twitter_card: Optional[str] = None
    twitter_site: Optional[str] = None
    schema_type: Optional[str] = None
    schema_markup: Optional[str] = Field(default=None, alias="schema_json")
    custom_head_tags: Optional[str] = None
    google_verification: Optional[str] = None
    bing_verification: Optional[str] = None
    robots_txt: Optional[str] = None
    sitemap_enabled: Optional[int] = None
    custom_header_scripts: Optional[str] = None
    custom_footer_scripts: Optional[str] = None


def format_mode_label(mode_raw: Optional[str]) -> str:
    m = (mode_raw or "standard").strip().lower()
    mapping = {
        "standard": "Standard",
        "native": "Standard",
        "fluency": "Fluency",
        "professional": "Fluency",
        "natural": "Natural",
        "casual": "Natural",
        "academic": "Academic",
        "creative": "Creative",
        "friendly": "Creative",
        "business": "Business",
        "formal": "Formal",
        "simple": "Simple",
        "concise": "Concise",
    }
    return mapping.get(m, m.capitalize() if m else "Standard")


def _parse_expiry_datetime(raw: Optional[str]) -> Optional[datetime]:
    """Parse an optional expiry date/datetime string into a UTC naive datetime."""
    if not raw or not str(raw).strip():
        return None
    s = str(raw).strip()
    if s.endswith("Z"):
        s = s[:-1]
    if "." in s:
        s = s.split(".", 1)[0]
    for fmt in (
        "%Y-%m-%d %H:%M:%S",
        "%Y-%m-%dT%H:%M:%S",
        "%Y-%m-%d %H:%M",
        "%Y-%m-%dT%H:%M",
        "%Y-%m-%d",
    ):
        try:
            dt = datetime.strptime(s, fmt)
            if fmt == "%Y-%m-%d":
                dt = dt.replace(hour=23, minute=59, second=59)
            return dt
        except ValueError:
            continue
    return None


def _parse_db_datetime(raw: Any) -> Optional[datetime]:
    """Best-effort parser for timestamps stored in SQLite or MySQL."""
    if not raw:
        return None
    if isinstance(raw, datetime):
        return raw.replace(tzinfo=None)
    s = str(raw).strip()
    if not s:
        return None
    if s.endswith("Z"):
        s = s[:-1]
    if "." in s:
        s = s.split(".", 1)[0]
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s[:19], fmt)
        except ValueError:
            continue
    return None


# ── Analytics Endpoint ──────────────────────────────────────────────────────

@router.get("/analytics")
async def get_analytics_overview(
    days: int = 14,
    admin: UserResponse = Depends(require_admin_user),
):
    """
    Returns platform-wide metrics, usage totals, plan breakdown, daily trends,
    mode/intensity distributions, top users, and recent activity.
    """
    timeframe_days = max(7, min(days, 90))
    now = datetime.utcnow()
    today_date = now.date()
    cutoff_7d = now - timedelta(days=7)
    cutoff_30d = now - timedelta(days=30)

    all_users = fetch_all("SELECT id, name, email, plan, usage_count, created_at FROM users")
    all_history = fetch_all(
        "SELECT id, user_id, original_text, rewritten_text, mode, level, word_count, created_at FROM history ORDER BY created_at DESC"
    )
    all_coupons = fetch_all("SELECT code, max_uses, used_count, redeemed_by, expires_at FROM coupons")

    total_users = len(all_users)
    total_rewrites = len(all_history)
    total_words = sum(int(h.get("word_count") or 0) for h in all_history)

    plan_counts = {"free": 0, "plus": 0, "pro": 0, "enterprise": 0, "starter": 0}
    new_users_7d = 0
    new_users_30d = 0
    users_by_id: Dict[str, Dict[str, Any]] = {}
    users_by_day: Dict[str, int] = {}

    for u in all_users:
        users_by_id[u["id"]] = u
        raw_name = str(u.get("plan") or "free").lower().strip()
        if raw_name in ("pro", "pro plan"):
            plan_counts["pro"] += 1
        elif raw_name in ("enterprise", "enterprise plan"):
            plan_counts["enterprise"] += 1
        elif raw_name in ("plus", "plus plan"):
            plan_counts["plus"] += 1
        elif raw_name in ("starter", "starter plan"):
            plan_counts["starter"] += 1
        else:
            plan_counts["free"] += 1

        u_dt = _parse_db_datetime(u.get("created_at"))
        if u_dt:
            if u_dt >= cutoff_7d:
                new_users_7d += 1
            if u_dt >= cutoff_30d:
                new_users_30d += 1
            day_key = u_dt.strftime("%Y-%m-%d")
            users_by_day[day_key] = users_by_day.get(day_key, 0) + 1

    active_subscribers = (
        plan_counts["plus"]
        + plan_counts["starter"]
        + plan_counts["pro"]
        + plan_counts["enterprise"]
    )
    conversion_rate = round((active_subscribers / total_users) * 100, 1) if total_users > 0 else 0.0
    estimated_mrr_usd = (
        (plan_counts["plus"] + plan_counts["starter"]) * 1
        + plan_counts["pro"] * 2
        + plan_counts["enterprise"] * 5
    )

    rewrites_today = 0
    rewrites_7d = 0
    words_7d = 0
    rewrites_by_day: Dict[str, int] = {}
    words_by_day: Dict[str, int] = {}
    mode_map: Dict[str, Dict[str, int]] = {}
    level_map: Dict[int, int] = {1: 0, 2: 0, 3: 0}
    user_history_agg: Dict[str, Dict[str, int]] = {}

    for h in all_history:
        wc = int(h.get("word_count") or 0)
        h_dt = _parse_db_datetime(h.get("created_at"))
        if h_dt:
            if h_dt.date() == today_date:
                rewrites_today += 1
            if h_dt >= cutoff_7d:
                rewrites_7d += 1
                words_7d += wc
            day_key = h_dt.strftime("%Y-%m-%d")
            rewrites_by_day[day_key] = rewrites_by_day.get(day_key, 0) + 1
            words_by_day[day_key] = words_by_day.get(day_key, 0) + wc

        mode_label = format_mode_label(h.get("mode"))
        if mode_label not in mode_map:
            mode_map[mode_label] = {"count": 0, "words": 0}
        mode_map[mode_label]["count"] += 1
        mode_map[mode_label]["words"] += wc

        try:
            lvl = int(h.get("level") or 2)
        except (TypeError, ValueError):
            lvl = 2
        if lvl in level_map:
            level_map[lvl] += 1

        uid = h.get("user_id")
        if uid:
            if uid not in user_history_agg:
                user_history_agg[uid] = {"rewrites": 0, "words": 0}
            user_history_agg[uid]["rewrites"] += 1
            user_history_agg[uid]["words"] += wc

    avg_words_per_rewrite = round(total_words / total_rewrites) if total_rewrites > 0 else 0

    daily_trends = []
    start_date = today_date - timedelta(days=timeframe_days - 1)
    for offset in range(timeframe_days):
        d = start_date + timedelta(days=offset)
        key = d.strftime("%Y-%m-%d")
        daily_trends.append({
            "date": key,
            "label": d.strftime("%b %d"),
            "rewrites": rewrites_by_day.get(key, 0),
            "words": words_by_day.get(key, 0),
            "new_users": users_by_day.get(key, 0),
        })

    mode_breakdown = []
    for m_name, agg in sorted(mode_map.items(), key=lambda kv: (-kv[1]["count"], kv[0])):
        pct = round((agg["count"] / total_rewrites) * 100, 1) if total_rewrites > 0 else 0.0
        mode_breakdown.append({
            "mode": m_name,
            "count": agg["count"],
            "words": agg["words"],
            "percentage": pct,
        })

    level_labels = {1: "Light", 2: "Moderate", 3: "Heavy"}
    level_total = sum(level_map.values())
    level_breakdown = []
    for lvl in (1, 2, 3):
        cnt = level_map[lvl]
        pct = round((cnt / level_total) * 100, 1) if level_total > 0 else 0.0
        level_breakdown.append({
            "level": lvl,
            "label": level_labels[lvl],
            "count": cnt,
            "percentage": pct,
        })

    top_users_list = []
    for uid, u in users_by_id.items():
        agg = user_history_agg.get(uid)
        rew_cnt = agg["rewrites"] if agg else int(u.get("usage_count") or 0)
        word_cnt = agg["words"] if agg else 0
        if rew_cnt > 0 or word_cnt > 0:
            top_users_list.append({
                "id": uid,
                "name": u.get("name") or "User",
                "email": u.get("email") or "",
                "plan": str(u.get("plan") or "free").lower().strip(),
                "rewrites": rew_cnt,
                "words": word_cnt,
            })
    top_users_list.sort(key=lambda item: (-item["words"], -item["rewrites"], item["name"]))
    top_users = top_users_list[:5]

    active_coupons = 0
    redeemed_coupons = 0
    expired_coupons = 0
    for c in all_coupons:
        max_u = int(c.get("max_uses") or 1)
        used_u = int(c.get("used_count") or (1 if c.get("redeemed_by") else 0))
        is_red = bool(used_u >= max_u or (c.get("redeemed_by") and max_u <= 1))
        exp_dt = _parse_expiry_datetime(str(c["expires_at"])) if c.get("expires_at") else None
        is_exp = bool(exp_dt and now > exp_dt)
        if is_red:
            redeemed_coupons += 1
        elif is_exp:
            expired_coupons += 1
        else:
            active_coupons += 1

    # Recent rewrites stream
    recent_stream = []
    for r in all_history[:12]:
        u = users_by_id.get(r.get("user_id") or "")
        orig = r.get("original_text") or ""
        rewr = r.get("rewritten_text") or ""
        recent_stream.append({
            "id": r["id"],
            "user_name": (u.get("name") if u else None) or "Anonymous",
            "user_email": (u.get("email") if u else None) or "",
            "original_snippet": (orig[:80] + "...") if len(orig) > 80 else orig,
            "rewritten_snippet": (rewr[:80] + "...") if len(rewr) > 80 else rewr,
            "word_count": r.get("word_count", 0),
            "mode": format_mode_label(r.get("mode")),
            "created_at": str(r["created_at"]),
        })

    return {
        "stats": {
            "total_users": total_users,
            "total_rewrites": total_rewrites,
            "total_words": total_words,
            "active_subscribers": active_subscribers,
            "total_coupons": len(all_coupons),
            "new_users_7d": new_users_7d,
            "new_users_30d": new_users_30d,
            "rewrites_today": rewrites_today,
            "rewrites_7d": rewrites_7d,
            "words_7d": words_7d,
            "avg_words_per_rewrite": avg_words_per_rewrite,
            "conversion_rate": conversion_rate,
            "estimated_mrr_usd": estimated_mrr_usd,
            "active_coupons": active_coupons,
            "redeemed_coupons": redeemed_coupons,
            "expired_coupons": expired_coupons,
        },
        "timeframe_days": timeframe_days,
        "plan_breakdown": plan_counts,
        "daily_trends": daily_trends,
        "mode_breakdown": mode_breakdown,
        "level_breakdown": level_breakdown,
        "top_users": top_users,
        "recent_activity": recent_stream,
    }


# ── User Management Endpoints ───────────────────────────────────────────────

@router.get("/users")
async def list_all_users(
    search: Optional[str] = None,
    plan_filter: Optional[str] = None,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    List all registered users with optional search and plan filtering.
    """
    query = "SELECT id, name, email, plan, role, usage_count, avatar_url, created_at FROM users WHERE 1=1"
    params = []

    if search:
        s_term = f"%{search.strip()}%"
        query += " AND (name LIKE ? OR email LIKE ?)"
        params.extend([s_term, s_term])

    if plan_filter and plan_filter.lower() != "all":
        p_filter = plan_filter.lower().strip()
        if p_filter == "plus":
            query += " AND LOWER(TRIM(COALESCE(plan, 'free'))) IN ('plus', 'starter')"
        elif p_filter == "free":
            query += " AND LOWER(TRIM(COALESCE(plan, 'free'))) = 'free'"
        else:
            query += " AND LOWER(TRIM(COALESCE(plan, 'free'))) = ?"
            params.append(p_filter)

    query += " ORDER BY created_at DESC"

    users_raw = fetch_all(query, tuple(params))
    users_list = []
    for u in users_raw:
        raw_plan = str(u.get("plan") or "free").lower().strip()
        users_list.append({
            "id": u["id"],
            "name": u["name"],
            "email": u["email"],
            "plan": raw_plan,
            "role": str(u.get("role") or "user").lower().strip(),
            "usage_count": u.get("usage_count", 0),
            "avatar_url": u.get("avatar_url"),
            "created_at": str(u["created_at"])
        })

    return {"total": len(users_list), "users": users_list}


@router.put("/users/{user_id}")
async def update_user(
    user_id: str,
    update_data: UserUpdateRequest,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Update a user's plan, role, or usage count.
    """
    user_row = fetch_one("SELECT id, name, email, plan, role, usage_count FROM users WHERE id = ?", (user_id,))
    if not user_row:
        raise HTTPException(status_code=404, detail="User not found.")

    updates = []
    params = []

    if update_data.plan is not None:
        updates.append("plan = ?")
        params.append(update_data.plan.lower())

    if update_data.role is not None:
        updates.append("role = ?")
        params.append(update_data.role.lower())

    if update_data.usage_count is not None:
        updates.append("usage_count = ?")
        params.append(update_data.usage_count)

    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided for update.")

    params.append(user_id)
    q_update = f"UPDATE users SET {', '.join(updates)} WHERE id = ?"
    execute_query(q_update, tuple(params))

    updated_user = fetch_one("SELECT id, name, email, plan, role, usage_count, avatar_url, created_at FROM users WHERE id = ?", (user_id,))
    logger.info("Admin %s updated user %s", admin.email, user_id)

    return {
        "message": "User updated successfully.",
        "user": {
            "id": updated_user["id"],
            "name": updated_user["name"],
            "email": updated_user["email"],
            "plan": updated_user.get("plan", "free"),
            "role": updated_user.get("role", "user"),
            "usage_count": updated_user.get("usage_count", 0),
            "avatar_url": updated_user.get("avatar_url"),
            "created_at": str(updated_user["created_at"])
        }
    }


@router.delete("/users/{user_id}")
async def delete_user(
    user_id: str,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Delete a user account and associated session/history records.
    """
    if user_id == admin.id:
        raise HTTPException(status_code=400, detail="You cannot delete your own admin account.")

    user_row = fetch_one("SELECT id, email FROM users WHERE id = ?", (user_id,))
    if not user_row:
        raise HTTPException(status_code=404, detail="User not found.")

    execute_query("DELETE FROM sessions WHERE user_id = ?", (user_id,))
    execute_query("DELETE FROM history WHERE user_id = ?", (user_id,))
    execute_query("DELETE FROM users WHERE id = ?", (user_id,))

    logger.info("Admin %s deleted user account %s (%s)", admin.email, user_id, user_row["email"])
    return {"message": f"User {user_row['email']} successfully deleted."}


# ── Coupon Management Endpoints ─────────────────────────────────────────────

@router.get("/coupons")
async def list_all_coupons(admin: UserResponse = Depends(require_admin_user)):
    """
    List all generated coupons with redemption and expiry details.
    """
    coupons_raw = fetch_all(
        "SELECT code, plan, max_uses, used_count, redeemed_by, redeemed_at, expires_at, created_at FROM coupons ORDER BY created_at DESC"
    )
    now = datetime.utcnow()
    coupons_list = []
    for c in coupons_raw:
        max_uses = int(c.get("max_uses") or 1)
        used_count = int(c.get("used_count") or (1 if c.get("redeemed_by") else 0))
        is_redeemed = bool(used_count >= max_uses or (c.get("redeemed_by") and max_uses <= 1))
        raw_exp = str(c["expires_at"]) if c.get("expires_at") else None
        exp_dt = _parse_expiry_datetime(raw_exp) if raw_exp else None
        is_expired = bool(exp_dt and now > exp_dt)
        if is_redeemed:
            status = "redeemed"
        elif is_expired:
            status = "expired"
        else:
            status = "active"

        coupons_list.append({
            "code": c["code"],
            "plan": c["plan"],
            "max_uses": max_uses,
            "used_count": used_count,
            "is_redeemed": is_redeemed,
            "is_expired": is_expired,
            "status": status,
            "redeemed_by": c.get("redeemed_by"),
            "redeemed_at": str(c["redeemed_at"]) if c.get("redeemed_at") else None,
            "expires_at": raw_exp,
            "created_at": str(c["created_at"])
        })
    return {"total": len(coupons_list), "coupons": coupons_list}


@router.post("/coupons/generate")
async def generate_coupons(
    request: GenerateCouponRequest,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Generate one or multiple promo coupon codes for plus, pro, or enterprise plans.
    """
    target_plan = request.plan.lower().strip()
    if target_plan not in ("plus", "pro", "enterprise", "starter"):
        raise HTTPException(status_code=400, detail="Invalid plan. Must be plus, pro, or enterprise.")

    now = datetime.utcnow()
    expires_at_str: Optional[str] = None
    if request.expires_at and request.expires_at.strip():
        exp_dt = _parse_expiry_datetime(request.expires_at)
        if not exp_dt:
            raise HTTPException(status_code=400, detail="Invalid expiry date format. Use YYYY-MM-DD or YYYY-MM-DDTHH:MM.")
        if exp_dt <= now:
            raise HTTPException(status_code=400, detail="Expiry date must be in the future.")
        expires_at_str = exp_dt.strftime('%Y-%m-%d %H:%M:%S')
    elif request.expires_in_days is not None:
        expires_at_str = (now + timedelta(days=request.expires_in_days)).strftime('%Y-%m-%d %H:%M:%S')

    generated_codes = []
    prefix = request.prefix.upper().strip() or "CLOAK"
    created_at = now.strftime('%Y-%m-%d %H:%M:%S')

    for _ in range(request.quantity):
        code_rand = secrets.token_hex(3).upper()
        code = f"{prefix}-{target_plan.upper()}-{code_rand}"

        q_ins = """
            INSERT INTO coupons (code, plan, max_uses, used_count, expires_at, created_at)
            VALUES (?, ?, ?, 0, ?, ?)
        """
        execute_query(q_ins, (code, target_plan, request.max_uses, expires_at_str, created_at))
        generated_codes.append(code)

    logger.info("Admin %s generated %d coupons for plan %s (expires_at=%s)", admin.email, len(generated_codes), target_plan, expires_at_str)
    return {
        "message": f"Successfully generated {len(generated_codes)} coupon code(s).",
        "codes": generated_codes,
        "plan": target_plan,
        "max_uses": request.max_uses,
        "expires_at": expires_at_str,
    }


@router.delete("/coupons/{code}")
async def revoke_coupon(
    code: str,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Revoke/delete a coupon code.
    """
    coupon = fetch_one("SELECT code FROM coupons WHERE code = ?", (code.strip(),))
    if not coupon:
        raise HTTPException(status_code=404, detail="Coupon code not found.")

    execute_query("DELETE FROM coupons WHERE code = ?", (code.strip(),))
    logger.info("Admin %s revoked coupon code %s", admin.email, code)
    return {"message": f"Coupon code {code} successfully revoked."}


@router.post("/update-credentials")
async def update_admin_credentials(
    request: AdminUpdateCredentialsRequest,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Allows an admin to change their email, name, or password.
    Requires current_password if is_first_login == 0.
    Resets is_first_login to 0 and returns a fresh JWT token.
    """
    from routes.auth import hash_password, verify_password, create_jwt_token

    admin_row = fetch_one("SELECT password_hash, salt, is_first_login FROM users WHERE id = ?", (admin.id,))
    if not admin_row:
        raise HTTPException(status_code=404, detail="Admin user record not found.")

    if request.current_password and request.current_password.strip():
        if not verify_password(request.current_password, admin_row["password_hash"], admin_row["salt"]):
            raise HTTPException(status_code=400, detail="Incorrect current password.")
    else:
        raise HTTPException(status_code=400, detail="Current password is required to change credentials.")

    updates = []
    params = []

    if request.name and request.name.strip():
        updates.append("name = ?")
        params.append(request.name.strip())

    if request.email and request.email.strip():
        new_email = request.email.strip().lower()
        if new_email != admin.email.lower():
            existing = fetch_one("SELECT id FROM users WHERE email = ? AND id != ?", (new_email, admin.id))
            if existing:
                raise HTTPException(status_code=400, detail="An account with this email address already exists.")
            updates.append("email = ?")
            params.append(new_email)

    if request.new_password and request.new_password.strip():
        pwd = request.new_password.strip()
        if len(pwd) < 6:
            raise HTTPException(status_code=400, detail="Password must be at least 6 characters long.")
        new_hash, new_salt = hash_password(pwd)
        updates.append("password_hash = ?")
        params.append(new_hash)
        updates.append("salt = ?")
        params.append(new_salt)

    updates.append("is_first_login = 0")

    if updates:
        sql = f"UPDATE users SET {', '.join(updates)} WHERE id = ?"
        params.append(admin.id)
        execute_query(sql, tuple(params))

    updated_user = fetch_one("SELECT id, name, email, plan, role, usage_count, is_first_login, avatar_url, created_at FROM users WHERE id = ?", (admin.id,))
    new_token = create_jwt_token(
        updated_user["id"],
        updated_user["email"],
        updated_user["name"],
        role=updated_user.get("role", "admin"),
        plan=updated_user.get("plan", "free"),
        usage_count=updated_user.get("usage_count", 0),
    )
    execute_query("INSERT INTO sessions (token, user_id) VALUES (?, ?)", (new_token, updated_user["id"]))

    return {
        "message": "Admin credentials successfully updated.",
        "user": updated_user,
        "token": new_token
    }


# ── SEO Management Endpoints (Technical & Non-Technical) ───────────────────

@router.get("/seo")
async def get_all_seo_settings(admin: UserResponse = Depends(require_admin_user)):
    """
    Returns all SEO configurations across all pages.
    """
    query = """
        SELECT page_slug, page_name, meta_title, meta_description, keywords,
               h1_title, h2_subtitle, canonical_url, robots_index,
               og_title, og_description, og_image, og_type,
               twitter_card, twitter_site, schema_type, schema_json,
               custom_head_tags, google_verification, bing_verification,
               robots_txt, sitemap_enabled, custom_header_scripts, custom_footer_scripts,
               updated_at
        FROM seo_settings
        ORDER BY CASE WHEN page_slug = 'global' THEN 0 WHEN page_slug = 'home' THEN 1 ELSE 2 END, page_slug ASC
    """
    rows = fetch_all(query)
    return {"pages": rows or []}


@router.get("/seo/{page_slug}")
async def get_single_page_seo(page_slug: str, admin: UserResponse = Depends(require_admin_user)):
    """
    Returns SEO settings for a specific page.
    """
    row = fetch_one("SELECT * FROM seo_settings WHERE page_slug = ?", (page_slug,))
    if not row:
        raise HTTPException(status_code=404, detail=f"SEO settings not found for page: {page_slug}")
    return row


@router.put("/seo/{page_slug}")
async def update_page_seo(
    page_slug: str,
    request: SeoSettingsUpdateRequest,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Updates technical and non-technical SEO parameters for a specific page.
    """
    existing = fetch_one("SELECT page_slug FROM seo_settings WHERE page_slug = ?", (page_slug,))
    if not existing:
        raise HTTPException(status_code=404, detail=f"SEO settings not found for page: {page_slug}")

    # Validate Schema JSON syntax if provided
    if request.schema_markup and request.schema_markup.strip():
        try:
            json.loads(request.schema_markup)
        except json.JSONDecodeError as json_err:
            raise HTTPException(status_code=400, detail=f"Invalid Schema JSON format: {str(json_err)}")

    fields_map = {
        "page_name": request.page_name,
        "meta_title": request.meta_title,
        "meta_description": request.meta_description,
        "keywords": request.keywords,
        "h1_title": request.h1_title,
        "h2_subtitle": request.h2_subtitle,
        "canonical_url": request.canonical_url,
        "robots_index": request.robots_index,
        "og_title": request.og_title,
        "og_description": request.og_description,
        "og_image": request.og_image,
        "og_type": request.og_type,
        "twitter_card": request.twitter_card,
        "twitter_site": request.twitter_site,
        "schema_type": request.schema_type,
        "schema_json": request.schema_markup,
        "custom_head_tags": request.custom_head_tags,
        "google_verification": request.google_verification,
        "bing_verification": request.bing_verification,
        "robots_txt": request.robots_txt,
        "sitemap_enabled": request.sitemap_enabled,
        "custom_header_scripts": request.custom_header_scripts,
        "custom_footer_scripts": request.custom_footer_scripts,
    }

    updates = []
    params = []
    for col, val in fields_map.items():
        if val is not None:
            updates.append(f"{col} = ?")
            params.append(val)

    if updates:
        sql = f"UPDATE seo_settings SET {', '.join(updates)}, updated_at = CURRENT_TIMESTAMP WHERE page_slug = ?"
        params.append(page_slug)
        execute_query(sql, tuple(params))

    updated = fetch_one("SELECT * FROM seo_settings WHERE page_slug = ?", (page_slug,))
    return {
        "message": f"SEO settings for '{page_slug}' successfully saved.",
        "seo": updated
    }


@router.post("/seo/reset/{page_slug}")
async def reset_page_seo(
    page_slug: str,
    admin: UserResponse = Depends(require_admin_user)
):
    """
    Resets a page's SEO settings to default optimal configuration.
    """
    from db import _seed_default_seo
    execute_query("DELETE FROM seo_settings WHERE page_slug = ?", (page_slug,))
    _seed_default_seo()
    updated = fetch_one("SELECT * FROM seo_settings WHERE page_slug = ?", (page_slug,))
    return {
        "message": f"SEO settings for '{page_slug}' reset to optimal defaults.",
        "seo": updated
    }


# ── Public SEO Route (Used by Frontend for Dynamic Meta Injection) ─────────

@router.get("/public/seo/{page_slug}")
async def get_public_seo(page_slug: str):
    """
    Publicly accessible endpoint for frontend pages to fetch live SEO tags and schema JSON-LD.
    Merges page-specific SEO with global defaults.
    """
    global_seo = fetch_one("SELECT * FROM seo_settings WHERE page_slug = 'global'") or {}
    page_seo = fetch_one("SELECT * FROM seo_settings WHERE page_slug = ?", (page_slug,)) or {}

    merged = dict(global_seo)
    for k, v in page_seo.items():
        if v is not None and str(v).strip():
            merged[k] = v

    return merged

