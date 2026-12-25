The unmodified [websockets 15.0.1](https://pypi.org/project/websockets/15.0.1/#files) pure-Python wheel
enables offline installs on macOS with Python 3.9. Only the synchronous Unix-domain client is used,
with compression and proxies disabled. See [the upstream license](websockets.LICENSE).

```text
SHA-256 f7a866fbc1e97b5c617ee4116daaa09b722101d4a3c170c787450ba409f9736f
```

## Included code and notices

ContextPins uses the original wheel in the source checkout. The installed executable copies its Python modules without altering them. The third-party code keeps its own terms. These files are also inside the executable.

- [websockets](https://github.com/python-websockets/websockets/tree/15.0.1) is distributed under [BSD-3-Clause](websockets.LICENSE).
- [async_timeout.py](https://github.com/python-websockets/websockets/blob/15.0.1/src/websockets/asyncio/async_timeout.py) credits [async-timeout](https://github.com/aio-libs/async-timeout/blob/v5.0.1/LICENSE) and the [typing_extensions](https://github.com/python/typing_extensions/blob/4.12.2/LICENSE) backport of `final`. See [the aio-libs notice](async-timeout.LICENSE), the full Apache License 2.0 in [typeshed.LICENSE](typeshed.LICENSE) and the [Python license](python.LICENSE).
- [datastructures.py](https://github.com/python-websockets/websockets/blob/15.0.1/src/websockets/datastructures.py#L162) credits a protocol from [typeshed](https://github.com/python/typeshed/blob/main/LICENSE). Its complete Apache and MIT notices are in [typeshed.LICENSE](typeshed.LICENSE).
- The upstream asyncio connection and legacy protocol use parts of Python's flow control and stream handling. Its synchronous client adapts SSL sending. See [CPython](https://github.com/python/cpython/blob/v3.12.8/LICENSE). The [license text](python.LICENSE) is identical to that in typing_extensions 4.12.2.
