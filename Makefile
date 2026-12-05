IMAGE := callguard
UID   := $(shell id -u)
GID   := $(shell id -g)
GIT_SHA := $(shell git rev-parse --short HEAD 2>/dev/null)
RUN   := docker run --rm --user $(UID):$(GID) -e GIT_SHA=$(GIT_SHA) -v $(PWD)/out:/app/out

run:        ## build + demo in Docker, under 3 minutes
	mkdir -p out && docker build --target runtime -t $(IMAGE):run . && $(RUN) $(IMAGE):run callguard demo

test:       ## full test suite in Docker
	docker build --target test -t $(IMAGE):test . && docker run --rm $(IMAGE):test

bench:      ## full benchmark (not part of run)
	mkdir -p out && docker build --target runtime -t $(IMAGE):run . && $(RUN) $(IMAGE):run callguard bench --n 20000

local-run:  ## without Docker
	uv sync --frozen && uv run callguard demo

local-test:
	uv sync --frozen && uv run pytest -q

lint:
	uv run ruff check src tests && uv run mypy src
