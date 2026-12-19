# Roadmap

Priorities for this integration, highest first. The [changelog](./CHANGELOG.md) has the details of finished work.

## Now: test against a live Hermes gateway

Until now the integration was tested only against a stand-in for Hermes. These steps move it to the real gateway.

1. **Live gateway tests.** Done. `tests/test_live_gateway.py` runs against a real gateway. Last checked with Hermes Agent 1.0.7 and Home Assistant 2026.12.2.
2. **Slow replies.** Done. Answers that take longer than two minutes no longer fail.
3. **Actions.** Done. All three return a response, and background runs report their result as an event.
4. **Sensors and README.** Done. Every entity shows a value the gateway really reports, and the README matches the code.
5. **A permanent test gateway.** Open. The checks above used a temporary one.

## Next

- Run the live tests in CI against a pinned Hermes release.
- Check voice replies from start to finish on a Voice PE device.

## Later

- Approve, deny or stop a background run from Home Assistant.
- Edit the gateway address, key and update interval without adding the integration again.
- Connect more than one gateway.
- Streaming replies, so speech starts before the full answer is ready.
