import argparse
import getpass

from auraframes.aura import Aura

if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Aura Frames CLI')
    parser.add_argument('--login', required=True, help='Login email')
    parser.add_argument('--password', help='Password (will prompt if not provided)')
    args = parser.parse_args()

    password = args.password or getpass.getpass('Password: ')

    aura = Aura()
    aura.login(email=args.login, password=password)
    aura.frame_api.get_frames()

# TODO: Port cloning / dumping example from working main.