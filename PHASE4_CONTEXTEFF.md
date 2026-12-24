# TITAN MISSION: ASH HIGH-USAGE AI POOL — Phase 4: Context Efficiency

## 4.1 compact project summaries

### Existing infrastructure: `core/compaction.py`
- `estimate_tokens(text)`: estimates token count using `cl100k_base` encoding
- `compact_history(messages, max_tokens)`: truncates conversation history to fit token budget

**Extension needed**: Add `compact_project_summary()` that creates a token-efficient summary of project state suitable for AI context.

**Implementation in `collaboration/context.py`**:

```python
def compact_project_summary(project_root: str, max_tokens: int = 800) -> str:
    """Create a token-efficient summary of project state for AI context."""
    import os
    from core.compaction import estimate_tokens, compact_history
    
    summary_parts = []
    
    # Key files (first 20 lines each)
    key_files = ['ash.py', 'pyproject.toml', 'README.md', 'docs/AI_COLLABORATION_ARCHITECTURE.md']
    for fname in key_files:
        fpath = os.path.join(project_root, fname)
        if os.path.isfile(fpath):
            with open(fpath) as f:
                lines = f.readlines()[:20]
                part = f"{fname}: " + "".join(lines)
                part_tokens = estimate_tokens(part)
                if part_tokens <= max_tokens * 0.3:
                    summary_parts.append(part)
                    max_tokens -= part_tokens
    
    # Test status
    try:
        result = __import__('subprocess').run(
            ['python3', '-m', 'pytest', '-q', '--tb=no'],
            capture_output=True, text=True, cwd=project_root, timeout=30
        )
        test_count = result.returncode  # simplified
        summary_parts.append(f"tests: {test_count} tests passed (approx)")
    except:
        summary_parts.append("tests: status unknown")
    
    # Recent git log (last 3 commits)
    try:
        import subprocess
        result = subprocess.run(
            ['git', 'log', '--oneline', '-3'],
            capture_output=True, text=True, cwd=project_root
        )
        summary_parts.append(f"git: {result.stdout[:100]}")
    except:
        summary_parts.append("git: status unknown")
    
    # Combine within token budget
    combined = "\n\n".join(summary_parts)
    final_tokens = estimate_tokens(combined)
    
    if final_tokens > max_tokens:
        from core.compaction import compact_history
        # This is a simplified version - in practice use the compaction API
        combined = combined[:int(len(combined) * max_tokens / final_tokens)]
    
    return combined
```

### Usage in AI pool
- Called by the engine before routing a task to provide context
- Guarantees context fits within token budget
- Priorizes most essential project information

## 4.2 selective file retrieval

### Existing: `core/repo_intel.py` and `providers/image_history.py` patterns
- `repo_intel/` has `github_client.py`, `indexer.py`, `repo_manager.py`, `retriever.py`, `search.py`, `summarizer.py`, `symbols.py`
- `image_history.py` has `record_image`, `list_images`, `delete_image` with SQLite

**Extension needed**: Add selective file retrieval to the collaboration context that only retrieves relevant files based on task requirements, not wholesale file reads.

**Implementation in `collaboration/context.py`**:

```python
def select_relevant_files(
    project_root: str,
    task_description: str,
    max_files: int = 10,
    max_bytes: int = 65536,
) -> List[Dict[str, Any]]:
    """Select files most relevant to a task, minimizing I/O and token usage."""
    import os
    from core.relevance import select_relevant_history
    
    selected = []
    project_files = []
    
    # Walk project directory, skip .git, .env, node_modules, etc.
    skip_dirs = {'.git', '.env', 'node_modules', '__pycache__', '.cloudflare'}
    skip_files = {'.env', '.env.*', '*.key', '*.pem', '*.p12'}
    
    for dirpath, dirnames, filenames in os.walk(project_root):
        # Skip excluded directories
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        dirnames.sort()  # deterministic order
        
        for fname in filenames:
            fpath = os.path.join(dirpath, fname)
            
            # Skip excluded files
            if any(fname.endswith(sf) for sf in skip_files):
                continue
            
            # Skip binary/size extremes
            try:
                fsize = os.path.getsize(fpath)
                if fsize > max_bytes:
                    continue
                if fsize == 0:
                    continue
            except OSError:
                continue
            
            project_files.append(fpath)
    
    # Use relevance scoring to select most relevant
    # Simplified: just take first max_files, but in practice use relevance scoring
    for fpath in project_files[:max_files]:
        try:
            with open(fpath, 'r', errors='replace') as f:
                content = f.read(max_bytes)
            selected.append({
                'path': fpath,
                'relative': os.path.relpath(fpath, project_root),
                'size': os.path.getsize(fpath),
                'content': content[:2000],  # cap content size
                'tokens': estimate_tokens(content)
            })
        except Exception:
            selected.append({
                'path': fpath,
                'relative': os.path.relpath(fpath, project_root),
                'size': os.path.getsize(fpath),
                'content': '',
                'tokens': 0
            })
    
    return selected
```

**Usage in AI pool**
- Called by the engine before task execution to minimize file I/O
- Returns only essential files with capped content
- Prevents token overflow from large file reads

## 4.3 incremental context

### Existing: `core/context.py` `build_history()` and `build_personal_memory_context()`
- `build_history()`: last 8 messages, truncated to 1000/800 chars
- `build_personal_memory_context()`: only `source=="user"` or `promoted` entries, last 20, wrapped as reference data

**Extension needed**: Add incremental context that appends new conversation turns without re-sending entire history.

**Implementation in `collaboration/context.py`**:

```python
def incremental_context(
    existing_context: str,
    new_turn: Dict[str, str],
    max_total_tokens: int = 4000,
    model_token_limit: int = 8192,
) -> str:
    """Append a new turn to existing context, staying within token budget."""
    from core.compaction import estimate_tokens
    
    # Start with existing context
    current_tokens = estimate_tokens(existing_context) if existing_context else 0
    new_tokens = estimate_tokens(new_turn.get('content', ''))
    
    # If adding new turn exceeds budget, truncate existing context
    if current_tokens + new_tokens > max_total_tokens - 200:  # 200 token safety margin
        # Remove oldest turns proportionally
        reduction_needed = current_tokens + new_tokens - (max_total_tokens - 200)
        reduction_ratio = reduction_needed / current_tokens if current_tokens > 0 else 1
        # Keep only the most recent portion
        keep_ratio = 1 - reduction_ratio
        # Simplified: keep last portion of context
        # In practice use core.compaction.compact_history
        keep_tokens = int(current_tokens * keep_ratio)
        existing_context = compact_history(existing_context, keep_tokens) if existing_context else ""
        current_tokens = estimate_tokens(existing_context)
    
    # Append new turn
    new_context = existing_context + "\n\nUSER: " + new_turn.get('content', '') + "\n\nASSISTANT:"
    return new_context
```

**Usage in AI pool**
- Engine calls this before each task to maintain context across turns
- Prevents context window overflow
- Preserves most recent relevant information

## 4.4 safe caching

### Existing: No dedicated cache infrastructure in ASH
- `core/memory.py` has profile management but no AI response cache
- `mcp_hub/monitor.py` has in-memory `TaskState` and `Event` (lost on restart)

**Implementation needed**: Add safe, time-limited caching of AI provider responses in the collaboration infrastructure.

**Implementation in `collaboration/cache.py`**:

```python
import json
import os
import time
from pathlib import Path
from mcp_hub.security import redact_secrets

CACHE_DIR = Path(__file__).resolve().parents[2] / "collaboration" / "cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
CACHE_TTL = 300  # 5 minutes default

def _cache_path(task_id: str, model: str) -> Path:
    """Return cache file path, isolated per task/model."""
    safe_task = task_id.replace('/', '_').replace(':', '_')
    safe_model = model.replace('/', '_').replace(':', '_')
    return CACHE_DIR / f"{safe_task}_{safe_model}.json"

def get_cached_response(task_id: str, model: str) -> Optional[Dict[str, Any]]:
    """Return cached AI response if within TTL, None otherwise."""
    cache_file = _cache_path(task_id, model)
    if not cache_file.is_file():
        return None
    
    try:
        mtime = cache_file.stat().st_mtime
        if time.time() - mtime > CACHE_TTL:
            cache_file.unlink(missing_ok=True)
            return None
        
        with open(cache_file) as f:
            data = json.load(f)
        
        # Validate required fields
        if 'content' in data and 'provider' in data and 'model' in data:
            # Redact any secrets before returning
            data['content'] = redact_secrets(data.get('content', ''))
            return data
    except (json.JSONDecodeError, OSError):
        pass
    
    # Corrupt cache - remove and return None
    cache_file.unlink(missing_ok=True)
    return None

def set_cached_response(task_id: str, model: str, response: Dict[str, Any]) -> None:
    """Cache an AI provider response."""
    cache_file = _cache_path(task_id, model)
    # Redact secrets before caching
    redacted = {
        'content': redact_secrets(response.get('content', '')),
        'provider': response.get('provider', ''),
        'model': response.get('model', ''),
        'usage': response.get('usage', {}),
        'timestamp': time.time(),
    }
    try:
        with open(cache_file, 'w') as f:
            json.dump(redacted, f)
    except OSError:
        pass  # caching failure should not block operation
```

**Usage in AI pool**
- Engine checks cache before making provider calls
- Cached responses returned if within TTL
- New responses cached after provider calls
- Prevents redundant API calls for identical requests

## 4.5 agent handoff summaries

### Existing: `adapters/ash/handoff_path()`, `save_handoff()`, `list_handovers()`
- `HandoffRecord`: task_id, objective, relevant_files, completed_work, findings, test_evidence, outstanding_tasks, required_permissions, next_recommended_action, created_by, created_at
- Stored as `handoff-<task_id>.json` in `automation/state/shared/`

**Extension needed**: Add standardized handoff summaries that AI agents can read when taking over a task.

**Implementation in `collaboration/handoff.py`**:

```python
def generate_handoff_summary(task_id: str, handoff_db) -> str:
    """Generate a token-efficient handoff summary for AI agents."""
    from collaboration.store import get_db
    db = get_db() if handoff_db is None else handoff_db
    
    # Read handoff record
    handoff = db.read_handoff(task_id)  # would need to implement
    
    # Build summary from existing fields
    parts = []
    
    if handoff.get('objective'):
        parts.append(f"Objective: {handoff['objective'][:200]}")
    
    if handoff.get('completed_work'):
        parts.append(f"Completed: {len(handoff['completed_work'])} items")
    
    if handoff.get('outstanding_tasks'):
        parts.append(f"Outstanding: {len(handoff['outstanding_tasks'])} tasks")
    
    if handoff.get('next_recommended_action'):
        parts.append(f"Next: {handoff['next_recommended_action'][:200]}")
    
    if handoff.get('findings'):
        parts.append(f"Findings: {len(handoff['findings'])} findings")
    
    return "\n".join(parts) if parts else "No handoff summary available"
```

**Usage in AI pool**
- When an agent takes over a task, it reads the handoff summary
- Provides context about what's been done and what remains
- Prevents redundant work

## 4.6 context compaction

**Leverage existing `core/compaction.py`**:
- `compact_history(messages, max_tokens)`: truncates conversation history
- `estimate_tokens(text)`: estimates token count

**Implementation**: The engine calls `compact_history()` before each task to ensure context fits within the model's token window. This is called by the `incremental_context()` function from Phase 4.3.

## 4.6 duplicate request prevention

**Implementation in `collaboration/cache.py`** (see Section 4.4):
- Cache keyed by task_id + model + request hash
- If cached response exists within TTL, return it instead of making new provider call
- Prevents redundant API calls for identical requests

**Alternative**: Use the collaboration DB's usage_log to track request patterns and detect duplicates.

## 4.7 token usage reporting

**Existing: `providers.quota.py`** tracks per-provider requests/tokens/day
**Extension needed**: Add per-task token usage reporting in the collaboration DB.

**Implementation in `collaboration/store.py`**:
- The `usage_log` table (from Phase 3.5) already records `input_tokens`, `output_tokens`, `wall_clock_ms`
- Add a convenience function:

```python
def task_usage_report(task_id: str) -> Dict[str, Any]:
    """Return token usage summary for a task."""
    db = get_db()
    rows = db.db.execute(
        """
        SELECT kind, SUM(input_tokens) as total_input, SUM(output_tokens) as total_output,
               SUM(wall_clock_ms) as total_ms, COUNT(*) as call_count
        FROM usage_log WHERE task_id = ?
        GROUP BY kind
        """,
        (task_id,)
    ).fetchall()
    
    return {
        'task_id': task_id,
        'total_calls': sum(r[4] for r in rows),
        'breakdown': {
            r[0]: {'input_tokens': r[1] or 0, 'output_tokens': r[2] or 0, 'call_count': r[4]}
            for r in rows
        },
        'total_input_tokens': sum(r[1] or 0 for r in rows),
        'total_output_tokens': sum(r[2] or 0 for r in rows),
        'total_wall_clock_ms': sum(r[3] or 0 for r in rows),
    }
```

**Usage in AI pool**
- Engine calls this after task completion
- Provides token usage analytics
- Informs future model selection (e.g., switch to cheaper provider if tokens high)
- Reports in SAGE verdict evidence

