# osprobe

AI-assisted **security testing harness for an operating system you own**.

osprobe is built so you can *do* the testing, not just talk about it:

- Mutation-fuzz a binary, a QEMU-booted kernel, or a network service on your OS
- Static-pattern review of your source tree
- **Persistent memory** — every command, event, finding, and note is stored in SQLite so nothing gets mixed up across sessions
- Optional LLM triage (hosted API **or free local model**); otherwise free heuristics

> Only use this against systems you own or are explicitly authorized to test.

## Quick start

```bash
cd osprobe
pip install -e ".[dev]"

# create the workspace (./.osprobe by default)
osprobe init

# register the included demo vulnerable parser
osprobe target add vuln --kind command \
  --argv "[\"python3\", \"examples/vulnerable_parser.py\"]" \
  --crash-exit 139 --crash-exit 134 --timeout 1

# seed a near-crash input, then fuzz
printf 'MAGIC\x00AAAAAAAAAAAAAAAAAAAA' > .osprobe/corpus/near.bin
osprobe fuzz vuln -n 200 --stop-on-crash --triage

# remember / recall anything
osprobe note "board boots with -serial stdio, panic on bad drive"
osprobe recall panic
osprobe ask "what crashes have we seen so far?"

# hands-on agent loop (fuzz + triage + suggestions)
osprobe agent vuln --steps 2 --batch 100
```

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

## AI / LLM — free by default

You do **not** need a paid plan.

| Mode | Setup | Cost |
|------|--------|------|
| Heuristics (default) | nothing | free |
| Local LLM (Ollama, LM Studio, …) | `OSPROBE_LLM_BASE_URL=http://127.0.0.1:11434/v1` + `OSPROBE_LLM_MODEL=…` | free |
| Hosted API | `OSPROBE_LLM_API_KEY=…` | paid to that provider |

Memory and fuzzing always work offline.

## Commands

```
osprobe init | status
osprobe target add|list
osprobe fuzz <target> [-n N] [--triage] [--stop-on-crash]
osprobe review <source-target>
osprobe agent <target> [--steps N] [--batch N]
osprobe findings [-v] [--untriaged]
osprobe triage [--id N]
osprobe history | recall <query> | note <text> | ask <question>
```

## Layout

```
.osprobe/
  memory.db     # sessions, events, targets, runs, findings, notes
  corpus/       # seed + kept inputs
  crashes/      # reproducers + sidecar logs
```

## Safety

osprobe is for **your** OS, lab VMs, and authorized engagements. It will not help with unauthorized access to other people's systems.
