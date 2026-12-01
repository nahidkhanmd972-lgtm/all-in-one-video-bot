   """
UniversalDL - Python FastAPI Backend API
Permitted video analysis, SSRF-protected URL validation, direct HTTP media inspection,
and modular authorized provider adapters. Does NOT bypass DRM, authentication, or copyright.
"""

import ipaddress
import os
import re
import socket
import uuid
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urlparse

import httpx
from dotenv import load_dotenv
from fastapi import FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

load_dotenv()

app = FastAPI(
    title="UniversalDL API",
    version="1.0.0",
    description="Permitted video analysis and download management backend for UniversalDL.",
)

raw_origins = os.getenv("ALLOWED_ORIGINS", "*")
allowed_origins = [o.strip() for o in raw_origins.split(",") if o.strip()] or ["*"]

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE", "OPTIONS"],
    allow_headers=["*"],
)

ADMIN_API_TOKEN = os.getenv("ADMIN_API_TOKEN", "")

DEMO_DOWNLOADS: List[dict] = []
DEMO_TICKETS: List[dict] = []
DEMO_CHECKOUTS: List[dict] = []

BLOCKED_HOST_PATTERNS = [
    re.compile(r"^localhost$", re.IGNORECASE),
    re.compile(r".*\.local$", re.IGNORECASE),
    re.compile(r".*\.internal$", re.IGNORECASE),
]


class AnalyzeRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=1024)


class DownloadCreateRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=1024)
    title: str = Field(..., min_length=1, max_length=180)
    platform: str = Field(..., min_length=1, max_length=60)
    format: str = Field(default="MP4", max_length=24)
    quality: str = Field(default="720p", max_length=24)
    file_size_label: str = Field(default="--", max_length=40)
    demo_mode: bool = True


class CheckoutCreateRequest(BaseModel):
    user_email: str = Field(..., min_length=3, max_length=160)
    requested_plan: str = Field(..., pattern="^(PREMIUM_MONTHLY|PREMIUM_YEARLY)$")
    amount_label: str = Field(..., min_length=2, max_length=40)


class SupportTicketRequest(BaseModel):
    user_email: str = Field(..., min_length=3, max_length=160)
    category: str = Field(..., min_length=2, max_length=60)
    subject: str = Field(..., min_length=2, max_length=120)
    message: str = Field(..., min_length=5, max_length=2000)


def is_private_or_loopback_ip(host: str) -> bool:
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast
    except ValueError:
        try:
            resolved = socket.gethostbyname(host)
            ip = ipaddress.ip_address(resolved)
            return ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved
        except Exception:
            return False


def validate_and_detect_platform(raw_url: str) -> tuple[str, str]:
    url = raw_url.strip()
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https"):
        raise HTTPException(status_code=400, detail="Only http and https URLs are permitted.")
    host = (parsed.hostname or "").lower()
    if not host or "." not in host:
        raise HTTPException(status_code=400, detail="Invalid hostname in URL.")
    if any(p.match(host) for p in BLOCKED_HOST_PATTERNS) or is_private_or_loopback_ip(host):
        raise HTTPException(status_code=403, detail="SSRF protection blocked private or local network URL.")

    path_lower = (parsed.path or "").lower()
    if host in ("youtube.com", "youtu.be") or host.endswith(".youtube.com"):
        return url, "YouTube"
    if host == "tiktok.com" or host.endswith(".tiktok.com"):
        return url, "TikTok"
    if host == "instagram.com" or host.endswith(".instagram.com"):
        return url, "Instagram"
    if host in ("facebook.com", "fb.watch") or host.endswith(".facebook.com"):
        return url, "Facebook"
    if path_lower.endswith((".mp4", ".webm", ".m4a")):
        return url, "Direct MP4"
    return url, "Authorized Source"


@app.get("/api/health")
async def health_check():
    return {
        "status": "ok",
        "service": "UniversalDL FastAPI",
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@app.post("/api/analyze")
async def analyze_video(payload: AnalyzeRequest):
    url, platform = validate_and_detect_platform(payload.url)

    if platform == "Direct MP4":
        try:
            async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
                head_res = await client.head(url)
                if head_res.status_code >= 400:
                    raise HTTPException(
                        status_code=422,
                        detail=f"Source returned HTTP {head_res.status_code}",
                    )
                content_type = head_res.headers.get("content-type", "video/mp4")
                content_length = head_res.headers.get("content-length")
                size_mb = (
                    f"{int(content_length) / (1024 * 1024):.1f} MB"
                    if content_length and content_length.isdigit()
                    else "Direct Stream"
                )
                file_name = url.split("/")[-1].split("?")[0] or "direct_video.mp4"
                is_audio = "audio" in content_type.lower() or url.lower().endswith(".m4a")
                return {
                    "sourceUrl": url,
                    "platform": platform,
                    "title": file_name,
                    "durationLabel": content_type,
                    "isDemoPreview": False,
                    "authorizationNote": f"Verified via live HTTP HEAD ({content_type}).",
                    "options": [
                        {
                            "quality": "Audio" if is_audio else "Source",
                            "format": "AUDIO_M4A" if is_audio else "MP4",
                            "sizeLabel": size_mb,
                            "downloadUrl": url,
                        }
                    ],
                }
        except HTTPException:
            raise
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Unable to inspect direct source: {exc}")

    return {
        "sourceUrl": url,
        "platform": platform,
        "title": f"Authorized {platform} Media Preview (DEMO)",
        "durationLabel": "03:42 (DEMO)",
        "isDemoPreview": True,
        "authorizationNote": (
            "DEMO adapter response. Connect an authorized platform API integration to inspect live streams. "
            "DRM-protected or private content is never bypassed."
        ),
        "options": [
            {"quality": "1080p", "format": "MP4", "sizeLabel": "~48.4 MB (DEMO)", "downloadUrl": url},
            {"quality": "720p", "format": "MP4", "sizeLabel": "~26.1 MB (DEMO)", "downloadUrl": url},
            {"quality": "480p", "format": "MP4", "sizeLabel": "~14.8 MB (DEMO)", "downloadUrl": url},
            {"quality": "360p", "format": "MP4", "sizeLabel": "~8.6 MB (DEMO)", "downloadUrl": url},
            {"quality": "128kbps", "format": "AUDIO_M4A", "sizeLabel": "~3.4 MB (DEMO)", "downloadUrl": url},
        ],
    }


@app.get("/api/downloads")
async def list_downloads():
    return {"items": DEMO_DOWNLOADS, "mode": "DEMO_IN_MEMORY"}


@app.post("/api/downloads")
async def create_download(payload: DownloadCreateRequest):
    url, _ = validate_and_detect_platform(payload.url)
    record = {
        "id": str(uuid.uuid4())[:12],
        "sourceUrl": url,
        "title": payload.title,
        "platform": payload.platform,
        "format": payload.format,
        "quality": payload.quality,
        "fileSizeLabel": payload.file_size_label,
        "status": "COMPLETED" if payload.demo_mode else "ACTIVE",
        "progressPercent": 100 if payload.demo_mode else 0,
        "demoMode": payload.demo_mode,
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    DEMO_DOWNLOADS.insert(0, record)
    return record


@app.delete("/api/downloads/{download_id}")
async def delete_download(download_id: str):
    global DEMO_DOWNLOADS
    DEMO_DOWNLOADS = [d for d in DEMO_DOWNLOADS if d["id"] != download_id]
    return {"deleted": download_id}


@app.post("/api/checkout/request")
async def create_checkout_request(payload: CheckoutCreateRequest):
    req = {
        "id": str(uuid.uuid4())[:12],
        "userEmail": payload.user_email,
        "requestedPlan": payload.requested_plan,
        "amountLabel": payload.amount_label,
        "status": "PENDING_VERIFICATION",
        "note": "Server-side payment verification required before activating Premium.",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    DEMO_CHECKOUTS.insert(0, req)
    return req


@app.post("/api/support/ticket")
async def create_support_ticket(payload: SupportTicketRequest):
    ticket = {
        "id": str(uuid.uuid4())[:12],
        "userEmail": payload.user_email,
        "category": payload.category,
        "subject": payload.subject,
        "message": payload.message,
        "status": "OPEN",
        "createdAt": datetime.now(timezone.utc).isoformat(),
    }
    DEMO_TICKETS.insert(0, ticket)
    return ticket


@app.get("/api/admin/metrics")
async def admin_metrics(x_admin_token: Optional[str] = Header(default=None)):
    if ADMIN_API_TOKEN and x_admin_token != ADMIN_API_TOKEN:
        raise HTTPException(status_code=403, detail="Admin token authorization required.")
    return {
        "mode": "DEMO_DATA",
        "totalUsers": 1284,
        "activeUsers24h": 418,
        "downloadRequests": 9420 + len(DEMO_DOWNLOADS),
        "successfulDownloads": 9112,
        "failedDownloads": 308,
        "premiumSubscribers": 196,
        "revenueOverview": "RM 2,410.00 (DEMO)",
        "adPerformanceCtr": "2.84%",
        "apiHealth": "99.94%",
        "serverCpuPercent": 34,
        "ramUsage": "4.9 GB / 8 GB",
        "storageUsage": "76.8 GB / 160 GB",
        "supportEmail": "nahidkhanmd972@gmail.co",
        "telegramBotUrl": "https://t.me/NahidHisabPro_Bot",
        "telegramGroupUrl": "https://t.me/+6VPP0vVabH4xNjNl",
    }