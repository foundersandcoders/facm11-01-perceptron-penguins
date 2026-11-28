# Tests _console_url: the evidence link opens this user's page in the AWS Cognito console, with the username URL-encoded.


def test_builds_console_link(mod):
    assert mod._console_url("eu-west-2", "eu-west-2_ABC", "jdoe") == (
        "https://eu-west-2.console.aws.amazon.com/cognito/v2/idp/user-pools/eu-west-2_ABC"
        "/user-management/users/details/jdoe?region=eu-west-2"
    )


def test_username_is_url_encoded(mod):
    url = mod._console_url("eu-west-1", "eu-west-1_X", "Google_123/ab+c@d.com")
    assert "/details/Google_123%2Fab%2Bc%40d.com?region=eu-west-1" in url  # "/" can't break out of the path


def test_region_used_for_host_and_query(mod):
    url = mod._console_url("us-east-1", "us-east-1_X", "u")
    assert url.startswith("https://us-east-1.console.aws.amazon.com/") and url.endswith("?region=us-east-1")
