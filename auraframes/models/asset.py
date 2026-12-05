from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
import uuid

from pydantic import BaseModel, Field, validator

VIDEO_UTIS = {
    "public.mpeg-4",
    "public.movie",
    "com.apple.quicktime-movie",
    "public.avi",
    "public.mpeg",
}


class TakenAtGranularity(str, Enum):
    EXACT = "exact"
    DAY = "day"
    MONTH = "month"
    YEAR = "year"
    UNKNOWN = "unknown"


class AssetPadding(BaseModel):
    top: float
    right: float
    bottom: float
    left: float


class AssetSetting(BaseModel):
    added_by_id: str
    asset_id: str
    created_at: str
    frame_id: str
    hidden: bool
    id: str
    last_impression_at: Optional[str] = None
    reason: str = "user"
    selected: bool
    updated_at: str
    updated_selected_at: Optional[str] = None


class Asset(BaseModel):
    # --- Core Identifiers & Ownership ---
    id: Optional[str] = None  # None until batch_update sync
    local_identifier: str
    user_id: Optional[str] = None
    source_id: str = "current"
    duplicate_of_id: Optional[str] = None
    user: Optional[Any] = None  # Server-hydrated User object

    # --- S3 Storage & File Metadata ---
    file_name: Optional[str] = None  # <uuid>.jpg on S3
    video_file_name: Optional[str] = None  # <uuid>.mp4 on S3
    original_file_name: Optional[str] = None
    raw_file_name: Optional[str] = None
    colorized_file_name: Optional[str] = None
    md5_hash: Optional[str] = None  # Base64-encoded MD5
    data_uti: str = "public.jpeg"  # e.g. "public.jpeg" or "public.movie"
    glaciered_at: Optional[str] = None
    unglacierable: Optional[bool] = False

    # --- Dimensions, Orientation & Rotation ---
    width: int
    height: int
    exif_orientation: int = 1
    rotation_cw: int = 0
    orientation: Optional[int] = None
    good_resolution: bool = True
    hdr: Optional[bool] = None
    panorama: Optional[bool] = None

    # --- Timestamps ---
    taken_at: str  # ISO-8601
    taken_at_granularity: Optional[TakenAtGranularity] = None
    taken_at_user_override_at: Optional[str] = None
    created_at_on_client: Optional[str] = None
    modified_at: Optional[str] = None
    uploaded_at: Optional[str] = None
    handled_at: Optional[str] = None

    # --- Video & Live Photo Fields ---
    duration: Optional[float] = None
    duration_unclipped: Optional[float] = None
    video_clip_start: Optional[float] = None
    video_clip_excludes_audio: Optional[bool] = None
    video_clipped_by_user_at: Optional[str] = None
    video_keyframe_time_seconds: Optional[float] = None
    is_live: Optional[bool] = False
    live_photo_off: Optional[bool] = None

    # --- Geolocation ---
    location: Optional[List[float]] = None  # [longitude, latitude]
    location_name: Optional[str] = None
    horizontal_accuracy: Optional[float] = None

    # --- Aspect-Ratio Crop Rectangles ---
    auto_landscape_16_10_rect: Optional[str] = None
    user_landscape_16_10_rect: Optional[str] = None
    auto_portrait_4_5_rect: Optional[str] = None
    user_portrait_4_5_rect: Optional[str] = None
    landscape_rect: Optional[str] = None
    user_landscape_rect: Optional[str] = None
    portrait_rect: Optional[str] = None
    user_portrait_rect: Optional[str] = None

    # --- Frame Selection & Burst / Subscription Flags ---
    selected: bool = True
    favorite: Optional[bool] = None
    is_subscription: bool = False
    upload_priority: int = 0
    burst_id: Optional[str] = None
    burst_selection_types: Optional[Any] = None
    represents_burst: Optional[bool] = None

    # --- Server-Hydrated CDN URLs & Padding ---
    thumbnail_url: Optional[str] = None
    video_url: Optional[str] = None
    widget_url: Optional[str] = None
    landscape_16_10_url: Optional[str] = None
    landscape_16_10_url_padding: Optional[AssetPadding] = None
    landscape_url: Optional[str] = None
    landscape_url_padding: Optional[AssetPadding] = None
    portrait_4_5_url: Optional[str] = None
    portrait_4_5_url_padding: Optional[AssetPadding] = None
    portrait_url: Optional[str] = None
    portrait_url_padding: Optional[AssetPadding] = None
    minibar_landscape_url: Optional[str] = None
    minibar_portrait_url: Optional[str] = None
    minibar_url: Optional[str] = None

    # --- Computed Properties ---

    @property
    def is_local_asset(self) -> bool:
        return self.id is None

    @property
    def is_video(self) -> bool:
        """Returns True if the asset represents a video."""
        if self.video_file_name or self.video_url:
            return True
        uti = (self.data_uti or "").lower()
        return uti in VIDEO_UTIS or "movie" in uti or "video" in uti

    @property
    def is_portrait(self) -> bool:
        """Returns True if the asset is portrait, accounting for rotation."""
        if self.rotation_cw in (90, 270) or self.exif_orientation in (5, 6, 7, 8):
            return self.width > self.height
        return self.height > self.width

    @property
    def latitude(self) -> Optional[float]:
        """Latitude from GeoJSON location ([lon, lat])."""
        return self.location[1] if self.location and len(self.location) >= 2 else None

    @property
    def longitude(self) -> Optional[float]:
        """Longitude from GeoJSON location ([lon, lat])."""
        return self.location[0] if self.location and len(self.location) >= 2 else None

    @property
    def date_taken_ms(self) -> int:
        """Date taken as epoch milliseconds."""
        dt = datetime.fromisoformat(self.taken_at.replace("Z", "+00:00"))
        return int(dt.timestamp() * 1000)

    def to_partial_id(self) -> AssetPartialId:
        """Converts to payload format for POST /v5/frames/{frame_id}/select_asset.json."""
        return AssetPartialId(id=self.id, local_identifier=self.local_identifier, user_id=self.user_id)


class AssetPartialId(BaseModel):
    id: Optional[str] = None
    local_identifier: Optional[str] = None
    user_id: Optional[str] = None

    @validator("id")
    def check_id_or_local_id(cls, _id, values):
        if not values.get("local_identifier") and not _id:
            raise ValueError("Either id or local_identifier is required")
        return _id

    def to_request_format(self) -> Dict[str, str]:
        """Converts to payload format for POST /v5/frames/{frame_id}/select_asset.json."""
        payload: Dict[str, str] = {}
        if self.user_id:
            payload["user_id"] = self.user_id
        if self.id:
            payload["asset_id"] = self.id
        else:
            payload["asset_local_identifier"] = self.local_identifier  # type: ignore[assignment]
        return payload
