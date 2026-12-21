# Three test tiers, with replay of recorded model calls

Tests run in three tiers. The offline tier needs no credentials and runs on every pull request. The live tier calls the real models and runs by hand or on a schedule. The deployed tier runs the tagged container against a service URL. The offline tier answers model calls from recordings made by the live tier, so replay is a required part of the build.

| Tier | Runs | Model calls | Needs |
| --- | --- | --- | --- |
| Offline | Every pull request | Fakes in unit tests. Recordings in fixture worlds and on the dev build half | Nothing secret |
| Live | By hand or on a schedule | The real platforms. Saves recordings, cost and time | Cloud credentials as secrets |
| Deployed | By hand, from a tag | The real platforms, from inside the image | Cloud credentials and a service URL |

Replay sits at the `ModelClient` interface. A recording holds the call's key, the parsed answer, the token counts and the model that answered. It holds no credentials and no request headers.

## Considered Options

- **Hand-written fake answers for every fixture.** They drift from what the model really returns, and they can't show that a reading prompt works.
- **Real model calls in pull-request CI.** Secrets would be exposed to pull requests, runs would be slow and would sometimes fail for reasons unrelated to the change.
- **Recording HTTP traffic.** It would tie every recording to one platform's wire format. Recording at our own interface works for both platforms.

## Consequences

- A fixture or prompt that changes has no recording until the live tier is run, and CI says so with `RecordingMissing`.
- Recordings are answers to dev and fixture inputs. They are excluded from the dev-wording check and from the container.
- Cost per alert is measured in the live and deployed tiers only. Replayed calls report no cost.
- A model call's input must be identical on every run of the same case, or its recording is never found. So no clock value and no run name goes into a prompt.
