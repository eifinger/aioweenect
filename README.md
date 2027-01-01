# aioweenect

Asynchronous Python client for the weenect API

[![GitHub Actions](https://github.com/eifinger/aioweenect/workflows/CI/badge.svg)](https://github.com/eifinger/aioweenect/actions?workflow=CI)
[![PyPi](https://img.shields.io/pypi/v/aioweenect.svg)](https://pypi.python.org/pypi/aioweenect)
[![PyPi](https://img.shields.io/pypi/l/aioweenect.svg)](https://github.com/eifinger/aioweenect/blob/master/LICENSE)
[![codecov](https://codecov.io/gh/eifinger/aioweenect/branch/master/graph/badge.svg)](https://codecov.io/gh/eifinger/aioweenect)
[![Downloads](https://pepy.tech/badge/aioweenect)](https://pepy.tech/project/aioweenect)

## Installation

```bash
$ pip install aioweenect
```

## Usage

```python
import asyncio

from aioweenect import AioWeenect

USER = "<YOUR_EMAIL>"
PASSWORD = "<YOUR_PASSWORD>"


async def main():
    """Show the last position of each tracker."""
    async with AioWeenect(username=USER, password=PASSWORD) as aioweenect:
        for tracker in await aioweenect.get_trackers():
            position = tracker["position"] or {}
            print(
                f"{tracker['name']}: lat {position.get('latitude')}, lon {position.get('longitude')}, "
                f"reported at {position.get('tracker_date')}"
            )


if __name__ == "__main__":
    asyncio.run(main())
```

The client uses the weenect API v5. It raises `WeenectAuthError` when the API rejects the
credentials, `WeenectConnectionError` when the API cannot be reached or fails, and
`WeenectError` for other rejected requests.
