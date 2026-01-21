# Feud Agent Invocation: Streaming+Caching vs Batching Analysis

**Date:** January 21, 2026

## Executive Summary

This analysis evaluates where **streaming + caching** or **batching** would be most cost-effective for agent invocations in the Feud VDD framework. Key findings:

1. **Batching is optimal** for Code Adversary reviews (already implemented via work scheduler)
2. **Streaming + caching** would benefit Builder Agent (spec sections, system prompts)
3. **Hybrid approach** needed: batch for reviews, cache for builder context
4. **No caching currently exists** - significant opportunity for cost reduction

---

## Current Invocation Patterns

### 1. Planning Agent
- **Frequency:** Once per project (startup)
- **Context Size:** ~50K-100K tokens (full canonical spec)
- **Current Method:** Streaming API
- **Batching Opportunity:** ❌ None (single invocation)
- **Caching Opportunity:** ⚠️ Low (one-time, but could cache spec parsing)

### 2. Builder Agent (Persistent)
- **Frequency:** 
  - `analyze_step()`: Once per step
  - `execute_step()`: Once per step
  - Multiple `invoke()` calls per step (for sub-tasks/file generation)
- **Context Size:** ~20K-50K tokens per invocation
  - Builder spec sections (reused across steps)
  - System prompt (same for all invocations)
  - Previous steps summary (grows over time)
  - Feedback document (updated per step)
- **Current Method:** Streaming API (or Batch API if enabled)
- **Batching Opportunity:** ⚠️ Limited
  - Steps are sequential (dependencies)
  - Each step needs immediate feedback
  - Sub-task invocations within a step could be batched
- **Caching Opportunity:** ✅ **HIGH**
  - System prompt (100% cache hit rate)
  - Builder spec sections (80-90% cache hit rate)
  - Spec extraction logic (same requirements referenced)

### 3. Code Adversary (Ephemeral)
- **Frequency:** Once per step (after commit)
- **Context Size:** ~30K-80K tokens
  - Canonical spec (same for all reviews)
  - Code diff (unique per step)
  - CI results (unique per step)
- **Current Method:** Streaming API (or Batch API if enabled)
- **Batching Opportunity:** ✅ **HIGH** (already implemented)
  - Work scheduler batches 2-3 reviews together
  - 50% cost savings via Batch API
  - Non-blocking (reviews don't block builder)
- **Caching Opportunity:** ✅ **MEDIUM**
  - Canonical spec (100% cache hit rate)
  - System prompt (100% cache hit rate)
  - CI result parsing (same format)

### 4. Spec Adversary (Ephemeral)
- **Frequency:** Only when spec changes proposed (infrequent)
- **Context Size:** ~10K-30K tokens
- **Current Method:** Streaming API
- **Batching Opportunity:** ❌ None (too infrequent)
- **Caching Opportunity:** ✅ **MEDIUM**
  - Canonical spec (100% cache hit)
  - System prompt (100% cache hit)

### 5. Spec Manager (Persistent)
- **Frequency:** Once per step (after review)
- **Context Size:** ~20K-40K tokens
- **Current Method:** Streaming API
- **Batching Opportunity:** ❌ None (sequential, needs immediate feedback)
- **Caching Opportunity:** ⚠️ Low (context changes per step)

---

## Cost Analysis

### Current Costs (Example: 20-step project)

**Planning:**
- 1 invocation × 100K tokens = $0.50 input + $2.50 output = **$3.00**

**Builder (20 steps, ~3 invocations each):**
- 60 invocations × 35K tokens avg = $10.50 input + $52.50 output = **$63.00**

**Code Adversary (20 steps, batched 3 at a time):**
- 7 batches × 60K tokens avg = $1.26 input + $6.30 output = **$7.56** (with 50% batch discount)
- Without batching: **$15.12**

**Spec Manager (20 steps):**
- 20 invocations × 30K tokens = $1.80 input + $9.00 output = **$10.80**

**Total: ~$84.36** (with review batching)

### Potential Savings with Caching

**Builder Agent Caching:**
- System prompt: ~2K tokens × 60 invocations = **$0.60 saved**
- Spec sections (80% hit rate): ~15K tokens × 48 hits = **$2.40 saved**
- **Total Builder savings: ~$3.00 (4.8% reduction)**

**Code Adversary Caching:**
- Canonical spec: ~40K tokens × 7 batches = **$0.84 saved**
- System prompt: ~2K tokens × 7 batches = **$0.04 saved**
- **Total Adversary savings: ~$0.88 (11.6% reduction)**

**Total potential savings: ~$3.88 (4.6% overall)**

---

## Recommendations

### Priority 1: Implement Caching for Builder Agent

**Why:**
- Builder has highest token usage (60 invocations)
- High cache hit rate for spec sections (80-90%)
- System prompt is 100% cacheable
- Low implementation complexity

**What to Cache:**
1. **System Prompt** (100% hit rate)
   - Cache key: `f"builder_system_prompt_{model}"`
   - Size: ~2K tokens
   - Lifetime: Project duration

2. **Builder Spec Sections** (80-90% hit rate)
   - Cache key: `f"builder_spec_{spec_hash}_{requirement_ids}"`
   - Size: ~10-20K tokens per section
   - Lifetime: Until spec changes

3. **Spec Extraction Results** (70-80% hit rate)
   - Cache key: `f"spec_extract_{spec_hash}_{requirements}"`
   - Size: ~5-15K tokens
   - Lifetime: Until spec changes

**Implementation:**
```python
# In ContextManager
class ContextCache:
    def __init__(self, cache_dir: Path):
        self.cache_dir = cache_dir / "context_cache"
        self.cache_dir.mkdir(exist_ok=True)
        self._memory_cache: dict[str, str] = {}
    
    def get_spec_section(self, spec_hash: str, requirements: list[str]) -> Optional[str]:
        cache_key = f"{spec_hash}_{','.join(sorted(requirements))}"
        if cache_key in self._memory_cache:
            return self._memory_cache[cache_key]
        
        # Check disk cache
        cache_file = self.cache_dir / f"{hashlib.sha256(cache_key.encode()).hexdigest()}.txt"
        if cache_file.exists():
            content = cache_file.read_text()
            self._memory_cache[cache_key] = content
            return content
        
        return None
    
    def set_spec_section(self, spec_hash: str, requirements: list[str], content: str):
        cache_key = f"{spec_hash}_{','.join(sorted(requirements))}"
        self._memory_cache[cache_key] = content
        
        # Persist to disk
        cache_file = self.cache_dir / f"{hashlib.sha256(cache_key.encode()).hexdigest()}.txt"
        cache_file.write_text(content)
```

**Changes Needed:**
- Add `ContextCache` to `ContextManager`
- Modify `get_builder_context()` to check cache before extracting spec
- Invalidate cache when builder spec changes (check hash)

**Expected Savings:** ~$3.00 per project (4.8% reduction)

---

### Priority 2: Implement Caching for Code Adversary

**Why:**
- Canonical spec is large (40K tokens) and reused 100%
- System prompt reused 100%
- Already using batching, caching complements it

**What to Cache:**
1. **Canonical Spec** (100% hit rate)
   - Cache key: `f"canonical_spec_{spec_hash}"`
   - Size: ~40K tokens
   - Lifetime: Project duration

2. **System Prompt** (100% hit rate)
   - Cache key: `f"code_adversary_system_prompt_{model}"`
   - Size: ~2K tokens
   - Lifetime: Project duration

**Implementation:**
- Similar to Builder caching
- Add to `get_code_adversary_context()`

**Expected Savings:** ~$0.88 per project (11.6% reduction on adversary costs)

---

### Priority 3: Enhance Review Batching

**Current State:**
- Work scheduler batches 2-3 reviews
- Uses Batch API for 50% discount
- Good, but could be optimized

**Improvements:**
1. **Increase batch size** when non-blocking
   - Current: max 3
   - Optimal: 5-7 (if context allows)
   - Savings: Additional 10-15% on review costs

2. **Smarter batching decisions**
   - Currently bypasses critical path items
   - Could batch non-critical items more aggressively
   - Use complexity estimates to optimize batch composition

**Expected Savings:** ~$1.50 per project (additional 10% on review costs)

---

### Priority 4: Sub-task Batching for Builder

**Opportunity:**
- Builder generates multiple files per step (sub-tasks)
- Currently: Sequential `invoke()` calls
- Could batch file generation requests within a step

**Challenges:**
- Files may depend on each other
- Need to maintain conversation context
- Complexity: Medium

**Implementation:**
```python
# In BuilderAgent._execute_sub_tasks()
# Instead of sequential:
for file_info in files:
    response, metrics = await self.invoke(prompt)

# Batch all file generation:
batch_prompts = [self._build_file_content_prompt(...) for file_info in files]
batch_results = await self.invoke_batch(batch_prompts)
```

**Expected Savings:** ~$2-3 per project (if 3+ files per step)

---

## Implementation Roadmap

### Phase 1: Builder Caching (Week 1)
- [ ] Add `ContextCache` class to `context_manager.py`
- [ ] Implement spec section caching
- [ ] Add cache invalidation on spec changes
- [ ] Add metrics to track cache hit rates
- **Expected:** 4.8% cost reduction

### Phase 2: Adversary Caching (Week 1-2)
- [ ] Extend `ContextCache` for canonical spec
- [ ] Cache system prompts for all agents
- [ ] Add cache warming on project start
- **Expected:** Additional 1.1% cost reduction

### Phase 3: Enhanced Batching (Week 2)
- [ ] Increase batch size to 5-7 when safe
- [ ] Improve batching heuristics
- [ ] Add batch composition optimization
- **Expected:** Additional 1.5% cost reduction

### Phase 4: Sub-task Batching (Week 3)
- [ ] Implement batch file generation in Builder
- [ ] Handle file dependencies
- [ ] Test with complex steps
- **Expected:** Additional 2-3% cost reduction

**Total Expected Savings: 9-10% overall cost reduction**

---

## Technical Considerations

### Cache Storage
- **Memory cache:** Fast, limited size (~100MB)
- **Disk cache:** Persistent, larger size (~1GB)
- **Hybrid:** Memory for hot items, disk for cold

### Cache Invalidation
- **Spec changes:** Invalidate all spec-related caches
- **Model changes:** Invalidate system prompt caches
- **Time-based:** Optional TTL (e.g., 24 hours)

### Cache Key Design
- Include: spec hash, requirements, model, agent type
- Exclude: step-specific data (feedback, previous steps)
- Format: `{agent_type}_{spec_hash}_{requirements}_{model}`

### Metrics
- Track cache hit/miss rates per agent
- Monitor cache size and eviction rates
- Report savings in metrics dashboard

---

## Comparison: Streaming+Caching vs Batching

| Agent | Current | Best Approach | Reason |
|-------|---------|---------------|--------|
| Planning | Streaming | Streaming + Cache | Single invocation, large context |
| Builder | Streaming | **Streaming + Cache** | High reuse, sequential steps |
| Code Adversary | Streaming/Batch | **Batch + Cache** | Can batch, canonical spec reused |
| Spec Adversary | Streaming | Streaming + Cache | Infrequent, but spec reused |
| Spec Manager | Streaming | Streaming | Sequential, context changes |

**Conclusion:** Hybrid approach optimal - cache for all, batch for reviews.

---

## Cost-Benefit Analysis

### Implementation Cost
- **Development time:** ~3 weeks
- **Complexity:** Medium
- **Testing:** Extensive (cache correctness critical)

### Runtime Cost
- **Memory:** ~100-200MB additional
- **Disk:** ~1GB cache storage
- **CPU:** Negligible (hash lookups)

### Benefit
- **Cost savings:** 9-10% per project
- **For 100 projects/year:** ~$840 savings
- **ROI:** Positive after ~10 projects

---

## Recommendations Summary

1. ✅ **Implement Builder caching** (highest impact, low complexity)
2. ✅ **Implement Adversary caching** (complements batching)
3. ✅ **Enhance review batching** (optimize existing)
4. ⚠️ **Sub-task batching** (evaluate complexity vs benefit)

**Total potential savings: 9-10% of API costs**
