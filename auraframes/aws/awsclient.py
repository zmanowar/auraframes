import boto3
import botocore

from auraframes.client import USER_AGENT


# TODO: Convert this to use os.environ vars?
class AWSClient:

    def __init__(self, pool_id: str, region_name='us-east-1', timeout_seconds=None):
        # boto3.set_stream_logger('', logging.DEBUG)

        self.region_name = region_name
        self.config = botocore.config.Config(user_agent=USER_AGENT)
        if timeout_seconds is not None:
            self.config = self.config.merge(botocore.config.Config(
                connect_timeout=timeout_seconds,
                read_timeout=timeout_seconds,
            ))
        self.cognito = boto3.client('cognito-identity', region_name=self.region_name)
        if pool_id:
            self.auth(pool_id)

    def auth(self, pool_id):
        ident_resp = self.cognito.get_id(IdentityPoolId=pool_id)
        cred_resp = self.cognito.get_credentials_for_identity(IdentityId=ident_resp['IdentityId'])
        self.credentials = cred_resp['Credentials']
