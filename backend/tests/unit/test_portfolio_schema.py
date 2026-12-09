import pytest
from pydantic import ValidationError

from app.schemas.Portfolio import CreatePortfolioPayload, UpdatePortfolioPayload


@pytest.mark.parametrize("model", [CreatePortfolioPayload, UpdatePortfolioPayload])
@pytest.mark.parametrize("url", ["https://cdn.example.com/icon.png", "https://example.com/a.png?v=2"])
def test_https_icon_url_is_kept(model, url):
    assert model(name="P", icon_url=url).icon_url == url


@pytest.mark.parametrize("url", ["", "   ", None])
def test_blank_icon_url_becomes_none(url):
    assert CreatePortfolioPayload(name="P", icon_url=url).icon_url is None


@pytest.mark.parametrize("url", ["", "   "])
def test_blank_icon_url_on_update_means_remove_it(url):
    # None leaves the image as it is; "" removes it.
    assert UpdatePortfolioPayload(name="P", icon_url=url).icon_url == ""
    assert UpdatePortfolioPayload(name="P").icon_url is None


@pytest.mark.parametrize("model", [CreatePortfolioPayload, UpdatePortfolioPayload])
@pytest.mark.parametrize("url", [
    "http://example.com/a.png",
    "javascript:alert(1)",
    "data:image/png;base64,AAAA",
    "file:///etc/passwd",
    "https://user:pass@example.com/a.png",
    "https:///no-host.png",
    "https://example.com/a b.png",
    "https://example.com/" + "a" * 500,
])
def test_unsafe_icon_url_is_refused(model, url):
    with pytest.raises(ValidationError):
        model(name="P", icon_url=url)
