import json
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from PIL import Image
from loguru import logger
from tqdm import tqdm

from auraframes.api.accountApi import AccountApi
from auraframes.api.activityApi import ActivityApi
from auraframes.api.assetApi import AssetApi
from auraframes.api.frameApi import FrameApi
from auraframes.api.peopleApi import PeopleApi
from auraframes.aws.s3client import S3Client
from auraframes.aws.sqsclient import SQSClient
from auraframes.client import Client
from auraframes.exif import ExifWriter
from auraframes.export import get_image_from_asset
from auraframes.models.asset import Asset, AssetPartialId
from auraframes.models.video import VideoAsset, UploadState
from auraframes.utils.io import build_path, write_model
from auraframes.utils.video import get_video_duration


SESSION_FILE = Path.home() / '.auraframes.json'


class Aura:

    def __init__(self):
        self._init_logger()
        self._client = Client()
        # TODO: Can probably use DI for passing around the client?
        self.account_api = AccountApi(self._client)
        self.frame_api = FrameApi(self._client)
        self.people_api = PeopleApi(self._client)
        self.activity_api = ActivityApi(self._client)
        self.asset_api = AssetApi(self._client)
        self.exif_writer = ExifWriter()

    def login(self, email: str, password: str):
        """

        :param email: The email of the account to authenticate with
        :param password: The password of the account to authenticate with
        :return: Authenticated Aura object
        """
        user = self.account_api.login(email, password)

        self._set_auth(user.auth_token, user.id)
        self._save_session(user.auth_token, user.id)

        return self

    def load_session(self) -> bool:
        """
        Attempts to load a saved session from ~/.auraframes.json.

        :return: True if a saved session was loaded, False otherwise
        """
        if not SESSION_FILE.exists():
            return False

        try:
            data = json.loads(SESSION_FILE.read_text())
            auth_token = data['auth_token']
            user_id = data['user_id']
        except (json.JSONDecodeError, KeyError):
            logger.warning('Invalid session file, ignoring')
            return False

        self._set_auth(auth_token, user_id)
        logger.info('Loaded saved session')
        return True

    def _set_auth(self, auth_token: str, user_id: str):
        self._client.add_default_headers({
            'X-Token-Auth': auth_token,
            'X-User-Id': user_id
        })

    def _save_session(self, auth_token: str, user_id: str):
        SESSION_FILE.write_text(json.dumps({
            'auth_token': auth_token,
            'user_id': user_id
        }))
        SESSION_FILE.chmod(0o600)
        logger.info(f'Session saved to {SESSION_FILE}')

    def main(self):
        pass

    def get_all_assets(self, frame_id: str):
        paginated_assets, cursor = self.frame_api.get_assets(frame_id)
        assets = paginated_assets
        while cursor:
            paginated_assets, cursor = self.frame_api.get_assets(frame_id, cursor=cursor)
            time.sleep(1)  # TODO: Make better (tm)
            assets.extend(paginated_assets)

        return assets

    def dump_frame(self, frame_id: str, path: str, download_images: bool = True, download_activities: bool = True):
        frame, _ = self.frame_api.get_frame(frame_id)
        frame_dir = build_path(path, f'{frame.name}-{frame.id}/')

        write_model(frame, build_path(frame_dir, 'frame.json'))

        if download_activities:
            activities = self.frame_api.get_activities(frame.id)
            write_model(activities, build_path(frame_dir, 'activities.json'))

        assets = self.get_all_assets(frame_id)
        write_model(assets, build_path(frame_dir, 'assets.json'))

        if download_images:
            self.download_images_from_assets(assets, build_path(frame_dir, f'asset_images/'))

    def download_images_from_assets(self, assets: list[Asset], base_path: str):
        failed_to_retrieve = []
        for asset in tqdm(assets):
            try:
                get_image_from_asset(asset, base_path, self.exif_writer)
            except Exception as e:
                failed_to_retrieve.append(asset)
        if len(failed_to_retrieve) > 0:
            logger.debug(f'Failed to retrieve {len(failed_to_retrieve)} assets.')

    def clone(self, source_frame, target_frame):
        # TODO: Read assets from one frame and immediately clones them to another (in memory)
        pass

    def upload_images(self):
        # TODO: tqdm, for each asset, upload_image
        # TODO: How do we know where the original dumped asset images are?
        #       Could rebuild the file path or store it in assets.json
        pass

    def upload_image(self, frame_id: str, image_path: str):
        try:
            image = Image.open(image_path)
        except Exception as e:
            logger.error(e)
            return

        local_identifier = str(uuid.uuid4())

        # Associate asset to the frame
        self.frame_api.select_asset(frame_id, AssetPartialId(local_identifier=local_identifier))

        # Upload image to S3
        s3_client = S3Client()
        file_name, md5 = s3_client.upload_file(
            open(image_path, 'rb').read(), '.jpg')

        taken_at = datetime.now(timezone.utc).isoformat()

        asset = Asset(
            local_identifier=local_identifier,
            file_name=file_name,
            md5_hash=md5,
            width=image.width,
            height=image.height,
            taken_at=taken_at,
            data_uti="public.jpeg",
        )

        self.asset_api.batch_update(asset)
        logger.info(f"Image asset synced: {file_name}")

        return asset

    def upload_video(self, frame_id: str, poster_image_path: str, video_file_path: str):
        local_identifier = video_file_path

        video_asset = VideoAsset(
            local_identifier=local_identifier,
            poster_image_path=poster_image_path,
            video_file_path=video_file_path,
        )

        # Associate asset to the frame
        self.frame_api.select_asset(frame_id, AssetPartialId(local_identifier=local_identifier))

        # Upload poster + video to S3
        s3_client = S3Client(timeout_seconds=300)
        video_asset = s3_client.upload_video_asset(video_asset)

        if video_asset.uploaded_state != UploadState.UPLOADED_S3:
            logger.error(f"Video upload failed after {video_asset.failure_count} attempt(s)")
            return video_asset

        # Sync metadata via batch_update
        from PIL import Image
        poster = Image.open(poster_image_path)

        duration = get_video_duration(video_file_path)

        asset = Asset.construct(
            local_identifier=local_identifier,
            file_name=video_asset.remote_image_key,
            video_file_name=video_asset.remote_video_key,
            md5_hash=video_asset.base64_md5_hash,
            height=poster.height,
            width=poster.width,
            data_uti='public.movie',
            duration=duration,
            duration_unclipped=duration,
            selected=True,
            upload_priority=0,
            orientation=1,
            rotation_cw=0,
            exif_orientation=1,
            video_clip_start=0.0,
        )
        self.asset_api.batch_update(asset)

        video_asset.uploaded_state = UploadState.SYNCED
        logger.info(f"Video asset synced: {video_asset.remote_video_key}")

        return video_asset

    def get_sqs(self):
        self.sqsClient = SQSClient()
        # TODO: Is this a hardcoded queue URL?
        queueUrl = self.sqsClient.get_queue_url('4ab446b4-33a7-4a76-881d-d545d153ab5a')
        return queueUrl

    def _init_logger(self):
        # logger.remove()  # remove / set this to debug if needed
        logger.add(sys.stderr, level="INFO", format="<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
                                                    "<level>{level: <8}</level> | "
                                                    "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
                                                    "<level>{message}</level> Context: {extra}")
        logger.add('logs/file_{time}.log')
