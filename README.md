
# Airport Lookup

This project is a practical demonstration of how to build applications with [Tarmac](http://github.com/tarmac-project/tarmac). It's a hands-on guide that shows you how to leverage Tarmac's unique features to create efficient and scalable distributed systems.

Tarmac is a unique approach to building distributed systems. It is an application framework that lets you create your application as a set of serverless-like functions.

Unlike traditional serverless functions, where you would deploy each function into a serverless platform, Tarmac offers a more efficient approach. With Tarmac, you can compose your functions into a single monolithic application instance or a set of microservices, enhancing your system's scalability and efficiency.

Tarmac lets you create small, testable logic, handles non-functional requirements, and enables you to run them where and how you see fit.

## Airport Lookup API

Five Go modules compile to WebAssembly guests. Each uses the standalone
[Go SDK](https://github.com/tarmac-project/sdk) and imports only the capabilities
it needs. The loader uses the parser in this checkout through a relative
replacement in its `go.mod`. Build from the complete repository.

| Guest | Role |
|---|---|
| `handlers/lookup` | Reads Redis first, then queries MySQL and caches the result. |
| `data/init` | Creates the airports table and calls seed at startup. |
| `data/seed` | Upserts 20 US airports at startup and hourly. |
| `data/load` | Calls fetch, parses CSV and upserts airport records. |
| `data/fetch` | Downloads the OurAirports CSV over HTTPS. |

The default configurations use the fixed seed. Neither exposes a CSV import
endpoint. In [monolith mode](config/tarmac-monolith.json), one Tarmac process
runs init, seed and lookup. In split mode, [data-manager](config/tarmac-data-manager.json)
runs init and seed while [lookup](config/tarmac-lookup.json) serves requests
against the same database.

## Build and verify

Use Go 1.25 or newer for the pinned runtime, Docker with Linux containers,
Python 3 and OpenSSL with `-addext`. From this repository's root, run

```sh
make tests
make lint  # requires golangci-lint
make build
tmp=$(mktemp -d)
git clone https://github.com/tarmac-project/tarmac.git "$tmp/runtime"
git -C "$tmp/runtime" checkout --detach 76b1f6599b0d5244c4063932d9a2924956557b62
(cd "$tmp/runtime" && CGO_ENABLED=0 GOOS=linux GOARCH=$(go env GOARCH) go build -o "$tmp/tarmac" ./cmd/tarmac)
python3 tests/sdk_smoke.py "$tmp/tarmac"
```

The build uses TinyGo 0.38.0 in Docker. The smoke test expects Docker and Go
to use the same CPU architecture. It starts fresh MySQL and Redis containers
on private networks without publishing ports. It verifies both deployment
modes, SQL and cache responses, malformed input and unknown codes. A third run
adds a temporary load route and serves a single CSV row at the fetch guest's
usual hostname using a test certificate trusted only inside that runtime.
The test removes its containers and networks on exit.

## Running the service

For an interactive split deployment, run the following command. The Compose files use the moving `unstable` runtime image and fixed container names and ports, including port 80 for lookup.

```console
$ make run
```

This project leverages Docker Compose to run the services and their dependencies. Once the lookup service starts and data is loaded, you can access the API by calling <http://localhost/>.

```console
$ curl -X POST http://localhost/ -d '{"local_code": "PHX"}'
{"ok":true,"source":"sql","airport":{"local_code":"PHX","name":"Phoenix Sky Harbor International Airport","country":"US","emoji":"🇺🇸","type":"large_airport","type_emoji":"🛫","status":"open"}}
```

Repeat the request to see `"source":"cache"`. Check `ok` even on HTTP 200. An unknown code returns `ok: false` with stage `sql_query` and error `airport not found`.

### Non-Functionals

One of the best things about Tarmac is its out-of-the-box, non-functional capabilities. With Tarmac, you can think less about making systems reliable and more about your application logic.

The below section provides a high-level overview of the non-functionals implemented within this service.

#### Health and Readiness Checks

This service offers out-of-the-box health and readiness checks accessible via the following end-points.

##### `/health`

The health end-point reflects the liveness of this service. The logic behind this end-point is to return a 200 OK once the HTTP server runs.

##### `/ready`

The pinned runtime checks maintenance mode and the configured key-value store. Verify MySQL separately with an uncached lookup.

#### Observability

This service leverages metrics and logging for observability.

##### Logging

Users can enable Debug and Trace logging via the environment variable configuration.

##### Metrics

Application metrics are exposed via the `/metrics` end-point. A dashboard is available at <http://localhost:3000> (username: admin, password: example).

#### Caching

This service leverages caching. Tarmac supports multiple caching backends via its Key:Value store interface. The default deployment uses Redis, with an in-memory cache used for the load-testing deployment.

## Project Structure

There are three critical directories within this repository: config, functions, & pkg.

### Config

The configuration directory holds both the Tarmac configuration and any ancillary configuration files.

### Functions

The functions directory is home to the source code for the various serverless functions that comprise this application. 

### Pkg

The pkg directory is a traditional Go packages directory with packages used and imported throughout this application.

## Contributions

Contributions to this project are welcome! If you have a simple suggestion, please open a pull request. You are encouraged to open an issue for more complex suggestions.
