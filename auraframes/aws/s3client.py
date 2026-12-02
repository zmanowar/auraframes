import base64
import boto3
import os
import uuid
import hashlib

from botocore.exceptions import ClientError
from loguru import logger

from auraframes.aws.awsclient import AWSClient
from auraframes.models.video import VideoAsset, UploadState

BUCKET_KEY = 'images.senseapp.co'
# TODO: May want to redact the pool ids -- read them in through config?
UPLOAD_IDENTITY_POOL_ID = 'us-east-1:b92826c0-8274-43db-abff-136977c13598'
AWS_UPLOAD_PART_SIZE = 16384


def get_md5(data):
    return base64.b64encode(hashlib.md5(data).digest()).decode('utf-8')


class ProgressTracker:
    def __init__(self, file_path):
        self._file_path = file_path
        self._size = os.path.getsize(file_path)
        self._seen_so_far = 0

    def __call__(self, bytes_amount):
        self._seen_so_far += bytes_amount
        percentage = (self._seen_so_far / self._size) * 100 if self._size > 0 else 100
        logger.info(f"Upload progress for {self._file_path}: {self._seen_so_far}/{self._size} ({percentage:.1f}%)")


class S3Client(AWSClient):
    s3_client = None

    def __init__(self, pool_id=None, region_name='us-east-1', timeout_seconds=None):
        super().__init__(pool_id if pool_id else UPLOAD_IDENTITY_POOL_ID, region_name,
                         timeout_seconds=timeout_seconds)

    def auth(self, pool_id):
        super().auth(pool_id)
        self.s3_client = boto3.client('s3', aws_access_key_id=self.credentials['AccessKeyId'],
                                      aws_secret_access_key=self.credentials['SecretKey'],
                                      aws_session_token=self.credentials['SessionToken'],
                                      config=self.config)

    def upload_file(self, data, extension):
        filename = f'{str(uuid.uuid4())}{extension}'
        self.s3_client.put_object(Body=data, Bucket=BUCKET_KEY, Key=filename)

        return filename, get_md5(data)

    def get_file(self, filename):
        return self.s3_client.head_object(Bucket=BUCKET_KEY, Key=filename)

    def check_s3_object(self, key: str, bucket: str = None) -> None:
        bucket = bucket or BUCKET_KEY
        try:
            meta = self.s3_client.head_object(Bucket=bucket, Key=key)
            logger.info(
                f"[FOUND] s3://{bucket}/{key} | "
                f"Size: {meta['ContentLength']} bytes | "
                f"Type: {meta.get('ContentType')} | "
                f"ETag: {meta.get('ETag')}"
            )
        except ClientError as e:
            code = e.response["Error"]["Code"]
            logger.warning(f"[MISSING / DENIED] s3://{bucket}/{key} -> HTTP {e.response['ResponseMetadata']['HTTPStatusCode']} ({code})")

    @staticmethod
    def compute_base64_md5(file_path):
        md5 = hashlib.md5()
        with open(file_path, 'rb') as f:
            for chunk in iter(lambda: f.read(8192), b''):
                md5.update(chunk)
        return base64.b64encode(md5.digest()).decode('utf-8')

    def _is_duplicate_on_s3(self, remote_key, base64_md5_hash):
        try:
            response = self.s3_client.head_object(Bucket=BUCKET_KEY, Key=remote_key)
            etag = response.get('ETag', '').strip('"')
            local_md5_hex = hashlib.md5(base64.b64decode(base64_md5_hash)).hexdigest()
            if etag == local_md5_hex:
                logger.info(f"Duplicate detected on S3 for key {remote_key}")
                return True
        except ClientError as e:
            if e.response['Error']['Code'] == '404':
                return False
            raise
        return False

    def upload_video_asset(self, asset: VideoAsset):
        if asset.remote_image_key is None:
            asset.remote_image_key = f'{uuid.uuid4()}.jpg'
        if asset.remote_video_key is None:
            asset.remote_video_key = f'{uuid.uuid4()}.mp4'

        if asset.base64_md5_hash is None:
            asset.base64_md5_hash = self.compute_base64_md5(asset.video_file_path)

        # Check for duplicate if previously uploaded
        if asset.uploaded_state == UploadState.UPLOADED_S3 and not asset.should_reupload:
            if self._is_duplicate_on_s3(asset.remote_video_key, asset.base64_md5_hash):
                logger.info("Video already exists on S3, skipping upload")
                return asset

        asset.uploaded_state = UploadState.UPLOADING_S3
        try:
            # Upload poster image
            logger.info(f"Uploading poster image: {asset.poster_image_path} -> {asset.remote_image_key}")
            poster_md5 = self.compute_base64_md5(asset.poster_image_path)
            with open(asset.poster_image_path, 'rb') as f:
                self.s3_client.put_object(
                    Body=f.read(),
                    Bucket=BUCKET_KEY,
                    Key=asset.remote_image_key,
                    ContentMD5=poster_md5,
                    ContentType='image/jpeg',
                    ACL='public-read'
                )

            # Upload video with progress tracking
            logger.info(f"Uploading video: {asset.video_file_path} -> {asset.remote_video_key}")
            progress = ProgressTracker(asset.video_file_path)
            self.s3_client.upload_file(
                asset.video_file_path,
                BUCKET_KEY,
                asset.remote_video_key,
                ExtraArgs={
                    'ContentType': 'video/mp4',
                    'ACL': 'public-read'
                },
                Callback=progress
            )

            asset.uploaded_state = UploadState.UPLOADED_S3
            asset.should_retry = False
            logger.info(f"Video upload complete: {asset.remote_video_key}")

        except (ClientError, ConnectionError, TimeoutError) as e:
            logger.error(f"Video upload failed: {e}")
            asset.uploaded_state = UploadState.UPLOAD_S3_FAILED
            asset.failure_count += 1
            asset.should_retry = True

        return asset
