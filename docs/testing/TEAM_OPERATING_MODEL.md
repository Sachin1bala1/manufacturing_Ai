# Multi-Agent Testing Operating Model

Branch: `testing/live-monitoring-multi-agent`

## Objective

Implement and validate, in testing phase only:

- Cross-incident memory of prior fixes
- Live monitoring with AI explanations
- Plant-knowledge troubleshooting

## Team Roles

- Manager Agent
  - Owns scope, sequencing, dependencies, and release gates
- Manufacturing Backend Engineer
  - Owns live monitoring contracts, persistence, retrieval, and explanation APIs
- Frontend/Product Engineer
  - Owns live incident UX, similar cases, actions, and RCA handoff flow
- AI/Reasoning Engineer
  - Owns deterministic-to-LLM explanation boundary and grounding rules
- Process Engineer Reviewer
  - Owns plant-ops realism review and escalation workflow validation
- Data/Statistics Reviewer
  - Owns validation metrics, similarity scoring review, and confidence calibration review
- Bug Finder / Integration Tester
  - Owns runtime, API, stale-state, and cross-app regression discovery

## Workstreams

### 1. Cross-Incident Memory

- Persist incident snapshots, actions, outcomes, and notes
- Retrieve similar prior cases
- Rank historically effective actions

### 2. Live AI Explanations

- Deterministic evidence bundle first
- AI wording second
- No unsupported causes or actions

### 3. Plant-Knowledge Troubleshooting

- SOP / knowledge retrieval
- Role-based next checks
- Escalation-aware guidance

## Testing Gates

### Contract Gate

- Frontend and backend contracts frozen before integration
- Empty-state and weak-evidence responses included

### Detection Gate

- Drift and outlier scenarios still pass
- Flatline and communication faults remain distinguishable from process drift

### Retrieval Gate

- Similar prior cases are evidence-backed
- Historically effective actions use stored outcomes, not guesswork

### Explanation Gate

- AI explanations cite deterministic evidence
- Low-confidence situations say so explicitly

### Regression Gate

- Manufacturing live page stays functional
- Existing incident timeline, handoff, methodology, and raw-data tabs stay functional

## Meeting Cadence

### Daily Standup

- What changed since last sync
- Blockers
- Contract changes

### Integration Review Every 2 Days

- Backend payload changes
- Frontend integration health
- High-risk bugs

### Go / No-Go Review

- Test gate status
- Open critical defects
- Ready to continue / hold decision

## Decision Rules

- Testing-phase work stays on this branch until gates are green
- Deterministic evidence outranks LLM output
- New UI must not remove current operational visibility
- Unverified historical patterns are labeled as analogs, not facts
