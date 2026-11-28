from uuid import NAMESPACE_URL, uuid5


APP_NAMESPACE = uuid5(NAMESPACE_URL, 'urn:posttech:synthetic-energy-network:v2')


def stable_uuid(kind, key):
    return uuid5(APP_NAMESPACE, f'{kind}:{key}')
