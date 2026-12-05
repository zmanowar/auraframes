import argparse
import getpass
import logging

from auraframes.aura import Aura
from auraframes.utils.video import extract_poster_frame

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Aura Frames CLI')
    parser.add_argument('--login', help='Login email (forces fresh login)')
    parser.add_argument('--password', help='Password (will prompt if --login is used without it)')
    parser.add_argument('--upload-video', help='Path to video file (MP4) to upload')
    parser.add_argument('--poster-image', type=float, default=5,
                        help='Seconds into the video to extract a poster frame (max 5, default 5)')
    parser.add_argument('--frame-id', help='Target frame ID for upload')
    parser.add_argument('--check-s3-object', help='S3 object key to check existence of')
    parser.add_argument('--debug', action='store_false', help='Enable debug logging for HTTP requests')
    args = parser.parse_args()

    if args.debug:
        logging.basicConfig()
        logging.getLogger("httpx").setLevel(logging.DEBUG)
        logging.getLogger("httpcore").setLevel(logging.DEBUG)

    aura = Aura()

    if args.login:
        password = args.password or getpass.getpass('Password: ')
        aura.login(email=args.login, password=password)
    elif not aura.load_session():
        parser.error('No saved session found. Use --login <email> to authenticate.')

    if args.check_s3_object:
        from auraframes.aws.s3client import S3Client
        s3_client = S3Client()
        s3_client.check_s3_object(args.check_s3_object)
    elif args.upload_video:
        if not args.frame_id:
            parser.error('--frame-id is required when using --upload-video')
        poster_path = extract_poster_frame(args.upload_video, args.poster_image)
        aura.upload_video(args.frame_id, poster_path, args.upload_video)
    else:
        from pprint import pprint
        frames = aura.frame_api.get_frames()
        if len(frames) == 1:
            assets, _ = aura.frame_api.get_assets(frames[0].id)
            pprint([asset.dict() for asset in assets])
        else:
            pprint([frame.dict() for frame in frames])
