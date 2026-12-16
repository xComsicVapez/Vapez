# osprobe

AI-assisted **security testing harness for an operating system you own**.

osprobe is built so you can *do* the testing, not just talk about it:

- Mutation-fuzz a binary, a QEMU-booted kernel, or a network service on your OS
- Static-pattern review of your source tree
- **Persistent memory** — every command, event, finding, and note is stored in SQLite so nothing gets mixed up across sessions
- **Crash dedupe + minimizer** — one bug is one finding (with a count), and `osprobe minimize` shrinks its reproducer
- **AI triage that gets better with hardware** — add your own or rented GPUs as backends; they share the work and vote
- **It learns from your corrections** — tell it a triage was wrong once and it remembers

> Only use this against systems you own or are explicitly authorized to test.

## Quick start

```bash
cd osprobe
pip install -e ".[dev]"

osprobe init

# register the included demo vulnerable parser
osprobe target add vuln --kind command \
  --argv "[\"python3\", \"examples/vulnerable_parser.py\"]" \
  --crash-exit 139 --crash-exit 134 --timeout 1

# seed a near-crash input, then fuzz
printf 'MAGIC\x00AAAAAAAAAAAAAAAAAAAA' > .osprobe/corpus/near.bin
osprobe fuzz vuln -n 200 --triage

osprobe findings -v          # one line per unique bug, with occurrence counts
osprobe minimize 1           # shrink finding #1's reproducer
osprobe feedback 1 wrong --severity low --note "intentional demo bug"

osprobe note "board boots with -serial stdio, panic on bad drive"
osprobe recall panic
osprobe ask "what crashes have we seen so far?"
osprobe agent vuln --steps 3 --batch 100
```

## Making the AI smarter with more hardware

osprobe does not train a model. What more hardware gives you is real, and each piece is tested:

| You add | What changes |
|---------|--------------|
| A **bigger model** on a bigger GPU | Give it a higher `--weight`; it counts for more in votes |
| **A second (third, ...) GPU/model** | Every crash is triaged by all of them in parallel and combined by weighted vote. The result reports how strongly they agreed |
| **More GPUs** | Findings are triaged in parallel across backends, so big campaigns finish sooner |
| **A flaky rented box** | Automatic failover and a circuit breaker; a dead backend never stalls a campaign |

A backend is any OpenAI-compatible server: Ollama, vLLM, llama.cpp, LM Studio, a rented RunPod / Vast.ai / Lambda machine running one of those, or a hosted API.

```bash
# your own GPU box on the LAN
osprobe backend add home-gpu --url http://192.168.1.50:11434/v1 --model llama3.1:8b --priority 10

# a bigger model on a rented A100 (key is read from an env var, never stored)
export RENTED_KEY=...
osprobe backend add a100 --url http://127.0.0.1:8000/v1 --model llama-3.1-70b \
  --api-key-env RENTED_KEY --weight 4 --concurrency 8 --tag gpu=A100

osprobe backend test        # latency, and warns if the model name isn't served there
osprobe backend list
osprobe backend disable a100    # when you stop paying for it
osprobe backend remove a100
```

`--llm-mode failover|ensemble|auto` controls routing (`auto` = ensemble once you have two or more backends).
Without any backend, everything still works using free offline heuristics.

### Renting a GPU safely

1. Start an OpenAI-compatible server on the rented machine (for example `vllm serve <model>` or `ollama serve`).
2. **Don't expose the port to the internet.** Tunnel it instead:
   `ssh -N -L 8000:localhost:8000 user@rented-host`, then register `http://127.0.0.1:8000/v1`.
3. A rented host is someone else's machine. Crash output can describe your OS internals, so osprobe
   **redacts prompts by default for any non-LAN host** (raw input bytes, addresses, and file paths are
   stripped). Note that a tunnel to `127.0.0.1` looks local to osprobe, so pass `--redact` explicitly for tunnelled
   rented boxes. Use `--no-redact` only for machines you control.
4. Source code is never sent to any model; source review is local pattern matching.

### How it learns

- Every crash gets a **signature** (status, signal, normalised crash lines). Repeats are counted, not duplicated, and the **smallest** input seen is kept as the reproducer. This holds across runs.
- `osprobe feedback <id> correct|wrong --severity S --note "..."` stores your correction. It is then (a) shown to the models as an example in future prompts, alongside similar past findings, and (b) applied directly by the offline heuristics to any finding with the same signature.
- Fuzzing feeds on itself: new crashing inputs join the corpus, and printable tokens in the corpus become a mutation dictionary.

This is in-context learning plus memory, not weight updates; its limits are the quality of the models you point it at.

## Testing an Apple-style OS

If your OS follows Apple's conventions (Mach-O executables, plist configuration, `launchd`-style services,
Swift/Objective-C/C++ userland, an XNU-like kernel), osprobe understands that vocabulary:

- **Crash detection and triage** recognise `EXC_BAD_ACCESS` / `EXC_BREAKPOINT`, `Thread N Crashed`, Swift
  `Fatal error: ... line N` traps (SIGTRAP/SIGILL), uncaught Objective-C exceptions, and `panic(cpu ...)` /
  `Kernel trap at`. Each gets a specific explanation and `lldb` guidance instead of a generic one.
- **Structured seeds.** Random bytes never get past a loader's magic-number check. `osprobe corpus seed
  --profile apple` writes valid Mach-O (arm64, x86_64, dylib), a universal binary, and XML and binary plists
  so mutations reach the load-command walker, section tables, and length fields. Mach-O and plist magic
  values are also in the mutation dictionary.
- **Source review** flags Swift `try!` / `as!` / force-unwraps / unsafe pointers, Objective-C `NSLog(var)` and
  `NSTask`, `system()`, `alloca()`, and kernel-style `copyin` / `copyout` / `kalloc` / `IOMalloc`.

```bash
osprobe corpus seed --profile apple
osprobe target add loader --kind command --argv '["./your-loader", "@@"]' --timeout 2
osprobe fuzz loader -n 2000 --triage

osprobe target add kernel-src --kind source --path ./xnu-like --glob '**/*.c' --glob '**/*.cpp'
osprobe review kernel-src
```

On the included demo loader (`examples/macho_loader.py`, five planted bugs) 600 iterations found 0 crashes
without the seeds and 4 to 5 distinct bugs with them.

The seeds follow the public `mach-o/loader.h` / `mach-o/fat.h` layouts and `file(1)` identifies them as valid
Mach-O. They are meant to exercise *your* loader, and have not been run through Apple's `dyld`.

## Targets

| Kind | What it exercises | How to register |
|------|-------------------|-----------------|
| `command` | Any argv; input via stdin or `@@` file | `--argv '["./myprog", "@@"]'` |
| `qemu` | Your kernel image under QEMU; input as a raw drive | `--kernel path/to/kernel` |
| `network` | TCP service on your OS | `--host 127.0.0.1 --port 1234` |
| `source` | Source tree for static review | `--path ./src` |

```bash
osprobe target add mykernel --kind qemu --kernel ./build/kernel.bin --timeout 10
osprobe target add mysrc    --kind source --path ./kernel
osprobe review mysrc
```

## Commands

```
osprobe init | status
osprobe target add|list
osprobe backend add|list|test|enable|disable|remove
osprobe corpus seed [--profile apple] | list
osprobe fuzz <target> [-n N] [--triage] [--stop-on-crash]
osprobe review <source-target>
osprobe agent <target> [--steps N] [--batch N]
osprobe findings [-v] [--untriaged]
osprobe triage [--id N]
osprobe feedback <id> correct|wrong|false-positive [--severity S] [--note T]
osprobe minimize <id> [--max-execs N]
osprobe history | recall <query> | note <text> | ask <question>
```

Environment fallback (a single backend named `env`, no `backend add` needed):
`OSPROBE_LLM_BASE_URL`, `OSPROBE_LLM_API_KEY`, `OSPROBE_LLM_MODEL`.

## Layout

```
.osprobe/
  memory.db      # sessions, events, targets, runs, findings, notes, feedback
  backends.json  # your GPUs/model servers (no secrets)
  corpus/        # seed + kept inputs
  crashes/       # reproducers (+ .min.bin) and sidecar logs
```

## Testing

```bash
python3 -m pytest
```

GPU behaviour is tested against mock OpenAI-compatible servers (failover, circuit breaker, weighted votes,
redaction, parallel throughput, concurrency limits). It has not been run against real rented GPUs.

## Safety

osprobe is for **your** OS, lab VMs, and authorized engagements. It will not help with unauthorized access to other people's systems.
