"""In-memory stand-in for the Discord HTTP API, shared by view and browser tests."""
import threading

import requests

from flasquelistan import discord

API = discord.DEFAULT_API_BASE_URL
DISCORD_CONFIG = {
    'DISCORD_API_BASE_URL': API,
    'DISCORD_BOT_SECRET': 'bot-secret',
    'DISCORD_GUILD_ID': 'guild1',
    'DISCORD_ACTIVE_ROLE_ID': 'role-active',
    'DISCORD_UNKNOWN_ROLE_ID': 'role-unknown',
}


def role(id, name, position, permissions=0, **kwargs):
    return {'id': id, 'name': name, 'position': position,
            'permissions': str(permissions), 'color': 0, **kwargs}


def member(id, roles, username=None, nick=None):
    return {'user': {'id': id, 'username': username or id, 'global_name': None},
            'nick': nick, 'roles': list(roles)}


class Response:
    def __init__(self, data=None, status_code=200, headers=None, json_error=False):
        self.data = data
        self.status_code = status_code
        self.headers = headers or {}
        self.json_error = json_error

    def json(self):
        if self.json_error:
            raise ValueError("not JSON")
        return self.data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.HTTPError(f"{self.status_code} error")


class FakeDiscord:
    """Stands in for requests.request, answering like the Discord API."""

    def __init__(self):
        self.roles = [
            role('guild1', '@everyone', 0),
            role('role-sg3', 'SG3', 1, color=0xff0000),
            role('role-sg2', 'SG2', 2),
            role('role-sg1', 'SG1', 3),
            role('role-soprano', 'Sopranos', 4),
            role('role-active', 'Aktiv', 4),
            role('role-admin', 'Admins', 5, permissions=1 << 3),
            role('role-integration', 'Some bot', 6, managed=True),
            role('role-bot', 'Streque bot', 10, managed=True),
            role('role-high', 'Above the bot', 11),
        ]
        self.members = [
            member('900', ['role-bot']),
            member('101', ['role-sg1', 'role-active']),
            member('102', ['role-sg2']),
            member('103', ['role-sg3'], username='ext', nick='Old bass'),
            member('104', ['role-active']),
        ]
        # Role changes made: {'method', 'user', 'role' or 'roles', 'reason'}
        self.writes = []
        # Responses for the next writes, used before the default.
        self.write_responses = []
        self.fail_reads = False
        # If set, returned for every GET instead of the real answer.
        self.read_response = None
        self._lock = threading.Lock()

    def __call__(self, method, url, headers=None, timeout=None, params=None, json=None):
        with self._lock:
            return self._handle(method, url, headers, timeout, params, json)

    def _handle(self, method, url, headers=None, timeout=None, params=None, json=None):
        assert timeout, "every Discord request needs a timeout"
        assert headers['Authorization'] == 'Bot bot-secret'
        path = url[len(API):]
        if self.fail_reads and method == 'GET':
            return Response({'message': 'nope'}, 500)
        if self.read_response and method == 'GET':
            return self.read_response
        if method == 'GET' and path == '/guilds/guild1/roles':
            return Response(self.roles)
        if method == 'GET' and path == '/guilds/guild1/members':
            members = sorted(self.members, key=lambda m: int(m['user']['id']))
            members = [m for m in members if int(m['user']['id']) > int(params['after'])]
            return Response(members[:params['limit']])
        if method == 'GET' and path == '/users/@me':
            return Response({'id': '900'})
        parts = path.split('/')  # ['', 'guilds', 'guild1', 'members', user, ...]
        if method in ('PATCH', 'PUT', 'DELETE') and parts[:4] == ['', 'guilds', 'guild1', 'members']:
            write = {'method': method, 'user': parts[4],
                     'reason': headers.get('X-Audit-Log-Reason')}
            if method == 'PATCH':
                assert len(parts) == 5
                write['roles'] = json['roles']
            else:
                assert len(parts) == 7 and parts[5] == 'roles'
                write['role'] = parts[6]
            self.writes.append(write)
            if self.write_responses:
                response = self.write_responses.pop(0)
                if response.status_code >= 400:
                    return response
            else:
                response = Response({})
            # Change the member like Discord would.
            roles = next(m for m in self.members if m['user']['id'] == parts[4])['roles']
            if method == 'PATCH':
                roles[:] = json['roles']
            elif method == 'PUT' and parts[6] not in roles:
                roles.append(parts[6])
            elif method == 'DELETE' and parts[6] in roles:
                roles.remove(parts[6])
            return response
        raise AssertionError(f"unexpected request {method} {url}")
