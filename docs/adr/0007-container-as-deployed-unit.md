# The container image is the deployed unit

The system runs as one container image, built from a Git tag and tagged with that version. The image holds `src/` and `config/` only. We chose this so that the holdout run uses exactly the build that was tested, and so that the running system can't read `data/dev/dataset.json` or the label files, which are not in the image.

- Configuration, including the service URL, comes from the environment (BRIEF §6).
- Cloud credentials are passed at run time and are never in the image.
- `runs/` is a mounted volume, so the journal, traces and `submissions.json` outlive the container.
- The image digest is written to the run record. An image can't read its own digest, so the launch command passes it as `AML_RUN__IMAGE_DIGEST`. With no registry, it is the image ID that `docker image inspect` gives.
- The image is built on the run machine from the tag. No registry is needed.

## Considered Options

- **Run from a virtual environment on a laptop.** Nothing would prove which code ran, and the working tree's dev data and labels would be readable by the process.

## Consequences

- The deployed tier must be rehearsed before the holdout session, because container networking and environment settings fail in ways the offline tier can't show.
- The launch commands in BP-15 are container commands.
