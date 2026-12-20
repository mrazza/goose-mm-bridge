import ssl
from unittest.mock import MagicMock
from unittest.mock import mock_open
from unittest.mock import patch
import urllib.error

import pytest

from config import Config
from mattermost_api import MattermostAPI


@pytest.fixture
def api():
    config = Config(mattermost_url="example.com", mattermost_token="token")
    return MattermostAPI(config=config)


@pytest.mark.asyncio
async def test_get_me(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "bot_id", "username": "bot"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        me = await api.get_me()
        assert me["id"] == "bot_id"
        assert me["username"] == "bot"


@pytest.mark.asyncio
async def test_create_post(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "post_id"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        post = await api.create_post("channel_id",
                                     "hello message",
                                     root_id="root_id")
        assert post["id"] == "post_id"

        # Verify request details
        args, kwargs = mock_url.call_args
        req = args[0]
        assert req.get_full_url() == "https://example.com:443/api/v4/posts"
        assert req.get_method() == "POST"


@pytest.mark.asyncio
async def test_api_http_error(api):
    with patch('urllib.request.urlopen') as mock_url:
        mock_error = urllib.error.HTTPError("url", 500, "Internal Server Error",
                                            {}, None)
        mock_url.side_effect = mock_error

        res = await api.get_me()
        assert res is None


@pytest.mark.asyncio
async def test_get_user(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "u1", "username": "user1"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        user = await api.get_user("u1")
        assert user["id"] == "u1"
        assert user["username"] == "user1"


@pytest.mark.asyncio
async def test_get_post(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "p1", "message": "hello"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        post = await api.get_post("p1")
        assert post["id"] == "p1"
        assert post["message"] == "hello"


@pytest.mark.asyncio
async def test_get_file_info(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "f1", "name": "test.txt"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        info = await api.get_file_info("f1")
        assert info["id"] == "f1"
        assert info["name"] == "test.txt"


@pytest.mark.asyncio
async def test_download_file(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'raw file data'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        data = await api.download_file("f1")
        assert data == b'raw file data'


@pytest.mark.asyncio
async def test_get_direct_channels(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'[{"id": "c1"}]'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        channels = await api.get_direct_channels()
        assert len(channels) == 1
        assert channels[0]["id"] == "c1"


@pytest.mark.asyncio
async def test_get_my_teams(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'[{"id": "t1"}]'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        teams = await api.get_my_teams()
        assert len(teams) == 1
        assert teams[0]["id"] == "t1"


@pytest.mark.asyncio
async def test_get_my_channels(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'[{"id": "c1"}]'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        channels = await api.get_my_channels("t1")
        assert len(channels) == 1
        assert channels[0]["id"] == "c1"


@pytest.mark.asyncio
async def test_get_channel_posts(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"posts": {"p1": {"id": "p1"}}}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        res = await api.get_channel_posts("c1", 1000)
        assert "p1" in res["posts"]
        args, _ = mock_url.call_args
        assert "since=1000" in args[0].get_full_url()


@pytest.mark.asyncio
async def test_get_thread(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"posts": {"p1": {"id": "p1"}}}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        res = await api.get_thread("p1",
                                   per_page=10,
                                   from_create_at=500,
                                   direction="down")
        assert "p1" in res["posts"]
        url = mock_url.call_args[0][0].get_full_url()
        assert "perPage=10" in url
        assert "fromCreateAt=500" in url
        assert "direction=down" in url


@pytest.mark.asyncio
async def test_search_posts(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"posts": {"p1": {"id": "p1"}}}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        res = await api.search_posts("t1", "query")
        assert "p1" in res["posts"]
        req = mock_url.call_args[0][0]
        assert req.get_method() == "POST"


@pytest.mark.asyncio
async def test_search_users(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'[{"id": "u1"}]'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        res = await api.search_users("term")
        assert res[0]["id"] == "u1"
        req = mock_url.call_args[0][0]
        assert req.get_method() == "POST"


@pytest.mark.asyncio
async def test_create_direct_channel(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "c1"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        res = await api.create_direct_channel(["u1", "u2"])
        assert res["id"] == "c1"
        req = mock_url.call_args[0][0]
        assert req.get_method() == "POST"


@pytest.mark.asyncio
async def test_update_post(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "p1", "message": "updated"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        res = await api.update_post("p1", "updated")
        assert res["message"] == "updated"
        req = mock_url.call_args[0][0]
        assert req.get_method() == "PUT"


@pytest.mark.asyncio
async def test_upload_file(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"file_infos": [{"id": "f1"}]}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        with patch('os.path.exists', return_value=True):
            with patch('mimetypes.guess_type',
                       return_value=('text/plain', None)):
                with patch('builtins.open',
                           mock_open(read_data=b"file content")):
                    res = await api.upload_file("c1", "test.txt")
                    assert res["file_infos"][0]["id"] == "f1"
                    req = mock_url.call_args[0][0]
                    assert req.get_method() == "POST"
                    assert "multipart/form-data" in req.get_header(
                        "Content-type")


@pytest.mark.asyncio
async def test_api_general_exception(api):
    with patch('urllib.request.urlopen') as mock_url:
        mock_url.side_effect = Exception("Generic connection failure")
        res = await api.get_me()
        assert res is None


@pytest.mark.asyncio
async def test_api_raw_exception(api):
    with patch('urllib.request.urlopen') as mock_url:
        mock_url.side_effect = Exception("Generic connection failure")
        res = await api.download_file("f1")
        assert res is None


@pytest.mark.asyncio
async def test_create_post_with_file_ids_and_props(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "post_id"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        post = await api.create_post("channel_id",
                                     "hello message",
                                     root_id="root_id",
                                     file_ids=["f1", "f2"],
                                     props={"from_bot": "true"})
        assert post["id"] == "post_id"


@pytest.mark.asyncio
async def test_update_post_with_props(api):
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "p1", "message": "updated"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen', return_value=mock_response):
        res = await api.update_post("p1", "updated", props={"edited": "true"})
        assert res["message"] == "updated"


@pytest.mark.asyncio
async def test_upload_file_non_existent(api):
    with patch('os.path.exists', return_value=False):
        res = await api.upload_file("c1", "nonexistent.txt")
        assert res is None


@pytest.mark.asyncio
async def test_upload_file_exception(api):
    with patch('os.path.exists', return_value=True):
        with patch('mimetypes.guess_type', return_value=('text/plain', None)):
            with patch('builtins.open', mock_open(read_data=b"file content")):
                with patch('urllib.request.urlopen',
                           side_effect=Exception("Upload limit exceeded")):
                    res = await api.upload_file("c1", "test.txt")
                    assert res is None


def test_ssl_verify_setting():
    insecure = MattermostAPI(config=Config(mattermost_url="example.com",
                                           mattermost_token="token",
                                           mattermost_ssl_verify=False))
    assert insecure.ssl_context.check_hostname is False
    assert insecure.ssl_context.verify_mode == ssl.CERT_NONE

    secure = MattermostAPI(config=Config(mattermost_url="example.com",
                                         mattermost_token="token",
                                         mattermost_ssl_verify=True))
    assert secure.ssl_context.check_hostname is True
    assert secure.ssl_context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.asyncio
async def test_request_passes_configured_timeout():
    api = MattermostAPI(config=Config(mattermost_url="example.com",
                                      mattermost_token="token",
                                      mattermost_http_timeout=12))
    mock_response = MagicMock()
    mock_response.read.return_value = b'{"id": "bot_id"}'
    mock_response.__enter__.return_value = mock_response

    with patch('urllib.request.urlopen',
               return_value=mock_response) as mock_url:
        await api.get_me()
        assert mock_url.call_args.kwargs["timeout"] == 12
        assert mock_url.call_args.kwargs["context"] is api.ssl_context

        await api.download_file("f1")
        assert mock_url.call_args.kwargs["timeout"] == 12
        assert mock_url.call_args.kwargs["context"] is api.ssl_context


@pytest.mark.asyncio
async def test_add_reaction_and_get_reactions(api):
    import json
    mock_add = MagicMock()
    mock_add.read.return_value = b'{"user_id": "bot_id", "post_id": "p1", "emoji_name": "white_check_mark"}'
    mock_add.__enter__.return_value = mock_add

    with patch('urllib.request.urlopen', return_value=mock_add) as mock_url:
        res = await api.add_reaction("bot_id", "p1", "white_check_mark")
        assert res["emoji_name"] == "white_check_mark"
        req = mock_url.call_args[0][0]
        assert req.get_method() == "POST"
        assert req.get_full_url() == "https://example.com:443/api/v4/reactions"
        assert json.loads(req.data.decode()) == {
            "user_id": "bot_id",
            "post_id": "p1",
            "emoji_name": "white_check_mark",
        }

    # Normal list response
    mock_list = MagicMock()
    mock_list.read.return_value = b'[{"user_id": "u1", "emoji_name": "x"}]'
    mock_list.__enter__.return_value = mock_list
    with patch('urllib.request.urlopen', return_value=mock_list) as mock_url:
        reactions = await api.get_reactions("p1")
        assert reactions == [{"user_id": "u1", "emoji_name": "x"}]
        req = mock_url.call_args[0][0]
        assert req.get_method() == "GET"
        assert req.get_full_url(
        ) == "https://example.com:443/api/v4/posts/p1/reactions"

    # Mattermost returns JSON null when a post has zero reactions
    mock_null = MagicMock()
    mock_null.read.return_value = b'null'
    mock_null.__enter__.return_value = mock_null
    with patch('urllib.request.urlopen', return_value=mock_null):
        assert await api.get_reactions("p1") == []
