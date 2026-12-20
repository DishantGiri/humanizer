"""One reusable, derived style per signed-in account."""

import json
from fastapi import APIRouter, Depends, HTTPException
from db import execute_query, fetch_one
from routes.auth import UserResponse, get_current_user_from_token
from writing import ProfileSamples, writing_profile

router = APIRouter(prefix="/api", tags=["writing"])
CurrentUser = Depends(get_current_user_from_token)


def saved_profile(user_id: str) -> dict | None:
    row = fetch_one("SELECT profile_json FROM writing_profiles WHERE user_id = ?", (user_id,))
    return json.loads(row["profile_json"]) if row else None


@router.get("/writing-profile")
def read_profile(user: UserResponse = CurrentUser):
    return saved_profile(user.id)


@router.post("/writing-profile")
def save_profile(request: ProfileSamples, user: UserResponse = CurrentUser):
    samples = list(dict.fromkeys(request.samples))
    profile = writing_profile(samples)
    if profile["word_count"] < 40:
        raise HTTPException(422, "Add at least 40 words of your own writing across the samples.")
    execute_query("REPLACE INTO writing_profiles (user_id, profile_json) VALUES (?, ?)",
                  (user.id, json.dumps(profile)))
    return profile


@router.delete("/writing-profile")
def delete_profile(user: UserResponse = CurrentUser):
    execute_query("DELETE FROM writing_profiles WHERE user_id = ?", (user.id,))
    return None
