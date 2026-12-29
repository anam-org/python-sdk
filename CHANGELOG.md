# Changelog

All notable changes to the anam Python SDK will be documented in this file.

This project adheres to [Semantic Versioning](https://semver.org/) and uses [Conventional Commits](https://www.conventionalcommits.org/) for automated releases.

<!-- version list -->

## v0.17.1-alpha.1 (2026-12-29)

### Bug Fixes

- **deps**: Require aiortc 1.17.1 so DTLS works with cryptography 51
  ([#92](https://github.com/anam-org/python-sdk/pull/92),
  [`434e81f`](https://github.com/anam-org/python-sdk/commit/434e81fb73fd6d9ea4ddfeddad50e671f09d9362))


## v0.17.0 (2026-12-21)


## v0.16.0 (2026-12-08)


## v0.16.0-alpha.2 (2026-12-07)

### Features

- Daily app-message protocol and REST-only start/stop
  ([#86](https://github.com/anam-org/python-sdk/pull/86),
  [`b3cdc40`](https://github.com/anam-org/python-sdk/commit/b3cdc408784d88f9aa8e2aaa92854787039650d2))


## v0.16.0-alpha.1 (2026-12-04)

### Documentation

- **client**: Drop the server-warning handler note
  ([#85](https://github.com/anam-org/python-sdk/pull/85),
  [`9f9ddac`](https://github.com/anam-org/python-sdk/commit/9f9ddac0a08e004f4203bd913202d7cb1503678c))

### Features

- **client**: Emit server warning signalling messages on AnamClient
  ([#85](https://github.com/anam-org/python-sdk/pull/85),
  [`9f9ddac`](https://github.com/anam-org/python-sdk/commit/9f9ddac0a08e004f4203bd913202d7cb1503678c))

### Testing

- **client**: Cover server warnings through the live session wrapper
  ([#85](https://github.com/anam-org/python-sdk/pull/85),
  [`9f9ddac`](https://github.com/anam-org/python-sdk/commit/9f9ddac0a08e004f4203bd913202d7cb1503678c))


## v0.15.0 (2026-12-04)


## v0.14.0-alpha.1 (2026-12-02)

### Bug Fixes

- **signalling**: Release gathering on teardown and announce the connection after the socket opens
  (ENGINE-39)
  ([`98162c8`](https://github.com/anam-org/python-sdk/commit/98162c80b6c79ea4c28902b580450a51202ec789))

- **signalling**: Send relay candidates after an accepted HTTP answer (ENGINE-39)
  ([`ddb8dec`](https://github.com/anam-org/python-sdk/commit/ddb8dec4f91798506d1b6123d32a1f322ee0e45c))

### Features

- Offer over HTTP (WHIP-style) when the engine enables it (ENGINE-39)
  ([`9b5ca7a`](https://github.com/anam-org/python-sdk/commit/9b5ca7aafcf57889c3444cc81fbded6264ebb22e))

### Refactoring

- **signalling**: Rename WHIP-style signalling to SDP over HTTP (ENGINE-39)
  ([`59026fb`](https://github.com/anam-org/python-sdk/commit/59026fbae74f897279b50f684540f01e31a39de8))

### Testing

- **signalling**: Fall back to the WebSocket on an invalid 201 answer (ENGINE-39)
  ([`728aeb9`](https://github.com/anam-org/python-sdk/commit/728aeb9202ec12b8baa78c73278b34310d253033))

- **signalling**: Tighten the SDP over HTTP tests (ENGINE-39)
  ([`cbf24d6`](https://github.com/anam-org/python-sdk/commit/cbf24d6651dab48e27bcb664e0a1a8a92d22e3b5))


## v0.13.1 (2026-11-27)


## v0.13.1-alpha.1 (2026-11-27)

### Bug Fixes

- **session**: Fail data-channel calls at once on an ending session
  ([#82](https://github.com/anam-org/python-sdk/pull/82),
  [`a57b730`](https://github.com/anam-org/python-sdk/commit/a57b7307cf598fd53f5975ad1167e388b9b226d8))

- **session**: Fail data-channel calls at once when the session is ending (ENG-4550)
  ([#82](https://github.com/anam-org/python-sdk/pull/82),
  [`a57b730`](https://github.com/anam-org/python-sdk/commit/a57b7307cf598fd53f5975ad1167e388b9b226d8))

- **session**: Raise SessionEndedError for calls on an ending session (ENG-4550)
  ([#82](https://github.com/anam-org/python-sdk/pull/82),
  [`a57b730`](https://github.com/anam-org/python-sdk/commit/a57b7307cf598fd53f5975ad1167e388b9b226d8))

### Documentation

- **session**: List SessionEndedError in the Raises sections of the data-channel calls
  ([#82](https://github.com/anam-org/python-sdk/pull/82),
  [`a57b730`](https://github.com/anam-org/python-sdk/commit/a57b7307cf598fd53f5975ad1167e388b9b226d8))


## v0.13.0 (2026-11-26)


## v0.13.0-alpha.2 (2026-11-25)

### Features

- **signalling**: Reconnect the WebSocket and keep the session
  ([#81](https://github.com/anam-org/python-sdk/pull/81),
  [`1333845`](https://github.com/anam-org/python-sdk/commit/1333845239a8311f74b92295ea9ef9f2fbe842db))


## v0.13.0-alpha.1 (2026-11-23)

### Bug Fixes

- **deps**: Drop Python 3.10 and bump dnspython to 2.9.2 for security advisories
  ([#80](https://github.com/anam-org/python-sdk/pull/80),
  [`a4db70c`](https://github.com/anam-org/python-sdk/commit/a4db70ceffc49dcc2930e1b54fd611a6526a3295))

### Chores

- **deps**: Bump aiohttp, multidict in uv.lock for security advisories
  ([#78](https://github.com/anam-org/python-sdk/pull/78),
  [`fad554a`](https://github.com/anam-org/python-sdk/commit/fad554a5ad86d527ba89d9f836fe05febbfc0417))

### Continuous Integration

- Remove low-risk/hot-fix auto-approve workflow (ENG-3724)
  ([#76](https://github.com/anam-org/python-sdk/pull/76),
  [`97ad34c`](https://github.com/anam-org/python-sdk/commit/97ad34c878b7c66ba54eaa71282320e63988e16f))

### Breaking Changes

- **deps**: Python 3.10 is no longer supported. The SDK now requires Python 3.11 or later.


## v0.12.0 (2026-10-01)

### Chores

- **deps**: Update vulnerable packages in uv.lock
  ([#74](https://github.com/anam-org/python-sdk/pull/74),
  [`fa8b2cf`](https://github.com/anam-org/python-sdk/commit/fa8b2cff30899fea4dd8c70a0babbb7192f8af61))


## v0.12.0-alpha.1 (2026-08-25)

### Documentation

- Clarify utterance IDs mark boundaries
  ([`77704dd`](https://github.com/anam-org/python-sdk/commit/77704ddec39ce26c9897be1cdcca080f99e01d85))

- Explain ordered talk stream utterances
  ([`f9efb26`](https://github.com/anam-org/python-sdk/commit/f9efb2626c49b4223577cb97c7f9f5640f3c737a))

- Note Cara-3 utterance ID behavior
  ([`ef53659`](https://github.com/anam-org/python-sdk/commit/ef53659611a51a7d19b4d01c7e37952645ae6437))

- Note talk stream idle timeout
  ([`dc3f71e`](https://github.com/anam-org/python-sdk/commit/dc3f71efa3557c050c3578836b4bc7fd0d0ad4ad))

### Features

- Support utterance IDs in talk streams
  ([`4a6c9d6`](https://github.com/anam-org/python-sdk/commit/4a6c9d6b87f1d6a750ae99bd921ffe1328e1c123))


## v0.11.0 (2026-08-18)


## v0.11.0-alpha.1 (2026-08-17)

### Bug Fixes

- Preserve utterance leading whitespace
  ([`05dd676`](https://github.com/anam-org/python-sdk/commit/05dd6760b89fecd860d29ec10c51ffac0d5fe49a))

- Validate utterance_id is a string before use
  ([`27f54a8`](https://github.com/anam-org/python-sdk/commit/27f54a897e89dc0260d2f6159a55d290c6c7b913))

### Features

- Support multi-utterance persona messages
  ([`71de2f3`](https://github.com/anam-org/python-sdk/commit/71de2f3a1c4668750f67606b63f748050142de84))


## v0.10.0 (2026-08-07)

### Documentation

- Remove session-token initialization guidance
  ([#70](https://github.com/anam-org/python-sdk/pull/70),
  [`2a23a63`](https://github.com/anam-org/python-sdk/commit/2a23a638808b3c5ccadfc1ed4b770ff4a9508c3d))


## v0.9.0-alpha.4 (2026-08-06)

### Features

- Session region controls ([#66](https://github.com/anam-org/python-sdk/pull/66),
  [`7d75bfc`](https://github.com/anam-org/python-sdk/commit/7d75bfca10f206d79e68c89d2f6a2196e08d50b8))


## v0.9.0-alpha.3 (2026-08-05)

### Features

- Support additional session request headers ([#69](https://github.com/anam-org/python-sdk/pull/69),
  [`a6d5947`](https://github.com/anam-org/python-sdk/commit/a6d594765a03e4367ef9c575db500929073bd163))


## v0.9.0-alpha.2 (2026-08-05)

### Bug Fixes

- Make auto-approval workflow bootstrap-safe ([#68](https://github.com/anam-org/python-sdk/pull/68),
  [`b6d7eb6`](https://github.com/anam-org/python-sdk/commit/b6d7eb67146905665405ea1574a05a82c8ebd32b))

- Retain API-key persona validation ([#68](https://github.com/anam-org/python-sdk/pull/68),
  [`b6d7eb6`](https://github.com/anam-org/python-sdk/commit/b6d7eb67146905665405ea1574a05a82c8ebd32b))

- Support token-authenticated messages ([#68](https://github.com/anam-org/python-sdk/pull/68),
  [`b6d7eb6`](https://github.com/anam-org/python-sdk/commit/b6d7eb67146905665405ea1574a05a82c8ebd32b))

### Continuous Integration

- Auto-approve low-risk and hot-fix PRs ([#68](https://github.com/anam-org/python-sdk/pull/68),
  [`b6d7eb6`](https://github.com/anam-org/python-sdk/commit/b6d7eb67146905665405ea1574a05a82c8ebd32b))

### Features

- Support pre-minted session tokens ([#68](https://github.com/anam-org/python-sdk/pull/68),
  [`b6d7eb6`](https://github.com/anam-org/python-sdk/commit/b6d7eb67146905665405ea1574a05a82c8ebd32b))


## v0.9.0-alpha.1 (2026-08-05)

### Features

- Forward engine routing overrides via ClientOptions.environment (ENG-2612)
  ([`fb073ad`](https://github.com/anam-org/python-sdk/commit/fb073ad29199c32dfadbd422b5a8ed0f2cfd7bd5))


## v0.8.0 (2026-08-03)


## v0.7.0-alpha.2 (2026-07-21)

### Documentation

- Clarify avatar video frame rate
  ([`a1d7553`](https://github.com/anam-org/python-sdk/commit/a1d75534af5f7c2b563b959c345a1469014cc634))

### Features

- Add widht/height to sessionOptions for Cara-4 portrait
  ([`89f6d92`](https://github.com/anam-org/python-sdk/commit/89f6d922a32ee744997022e984e2dd424103370b))


## v0.7.0-alpha.1 (2026-07-08)

### Documentation

- Default examples to use Cara-4
  ([`a03f4b1`](https://github.com/anam-org/python-sdk/commit/a03f4b1c19d3da7d8d7e832146493fb78d1d00e2))

### Features

- Director notes API
  ([`e49ef36`](https://github.com/anam-org/python-sdk/commit/e49ef3640448a9994e89aebeb2ee770e3e392e10))


## v0.6.0 (2026-06-17)


## v0.5.0-alpha.2 (2026-06-17)

### Features

- Start sessions via direct API-key route
  ([`ea783e0`](https://github.com/anam-org/python-sdk/commit/ea783e0e15da20abcd8f783439220c0bb5a9a077))


## v0.5.0-alpha.1 (2026-06-02)

### Documentation

- Add direct egress description and warning for the experimental nature of the feature
  ([`01a58bb`](https://github.com/anam-org/python-sdk/commit/01a58bba0c3addf8bcbef93ef455690048a91791))

### Features

- Expand sessionOptions with egressOptions
  ([`01a58bb`](https://github.com/anam-org/python-sdk/commit/01a58bba0c3addf8bcbef93ef455690048a91791))

- Introducing direct egress support for 3rd party real-time network delivery via
  sessionOptions.egress; add support for Daily rooms
  ([`01a58bb`](https://github.com/anam-org/python-sdk/commit/01a58bba0c3addf8bcbef93ef455690048a91791))


## v0.4.0 (2026-04-16)


## v0.4.0-alpha.3 (2026-04-16)

### Features

- Pin high video quality ([#53](https://github.com/anam-org/python-sdk/pull/53),
  [`4b14292`](https://github.com/anam-org/python-sdk/commit/4b142928143550de7fcfc8fc0ef3e24397abf80f))


## v0.4.0-alpha.2 (2026-03-20)

### Features

- Add USER_SPEECH_STARTED and USER_SPEECH_ENDED events
  ([#46](https://github.com/anam-org/python-sdk/pull/46),
  [`11713ed`](https://github.com/anam-org/python-sdk/commit/11713ed8f2839ba29e2df97ad99902d7517cafd1))


## v0.4.0-alpha.1 (2026-02-26)

### Features

- Add TalkMessageStream support
  ([`b93623a`](https://github.com/anam-org/python-sdk/commit/b93623aff48d15bcb3dea71c4c36813e5b0c8aa3))


## v0.3.0 (2026-02-18)


## v0.3.0-alpha.1 (2026-02-18)

### Features

- Support session options
  ([`530ca09`](https://github.com/anam-org/python-sdk/commit/530ca09b3c8004fa1135eee08e1efd87ed9ed6ba))


## v0.2.0 (2026-02-12)

### Chores

- **deps**: Bump cryptography from 46.0.3 to 46.0.5
  ([`9bc6ba8`](https://github.com/anam-org/python-sdk/commit/9bc6ba878ad5c7e773b0f24d716f14f66268add6))


## v0.2.0-alpha.2 (2026-02-10)

### Bug Fixes

- Expose send_user_audio publicly
  ([`308b50e`](https://github.com/anam-org/python-sdk/commit/308b50e321a27c0a065a11c41951717297302cb2))


## v0.2.0-alpha.1 (2026-02-06)

### Chores

- Clean session end handling
  ([`ff99c57`](https://github.com/anam-org/python-sdk/commit/ff99c57d3930319c1acabe778723948f233ebf38))

### Documentation

- Change anam-ai to anam
  ([`2b725fc`](https://github.com/anam-org/python-sdk/commit/2b725fc4835d7180c8139828c267f31b740c702c))

### Features

- Support user audio input
  ([`be8f8bd`](https://github.com/anam-org/python-sdk/commit/be8f8bd897593659498ea497321c3611702a7246))


## v0.1.0 (2026-01-27)


## v0.0.1 (2026-01-27)


## v0.0.1-alpha.1 (2026-01-27)

- Initial Release
