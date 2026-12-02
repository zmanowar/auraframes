import argparse
import getpass

from auraframes.aura import Aura

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Aura Frames CLI')
    parser.add_argument('--login', help='Login email (forces fresh login)')
    parser.add_argument('--password', help='Password (will prompt if --login is used without it)')
    args = parser.parse_args()

    aura = Aura()

    if args.login:
        password = args.password or getpass.getpass('Password: ')
        aura.login(email=args.login, password=password)
    elif not aura.load_session():
        parser.error('No saved session found. Use --login <email> to authenticate.')

    aura.frame_api.get_frames()

# TODO: Port cloning / dumping example from working main.
