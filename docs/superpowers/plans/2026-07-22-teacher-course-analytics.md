# Teacher Course Analytics Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Add a teacher-only course analytics API and `/analytics` page backed by persisted assessment data.

**Architecture:** Aggregate the latest attempt for each course student task in the course service layer and expose typed Pydantic responses from the existing course router. Add a typed frontend API client and React Query page that reuses existing dashboard primitives.

**Tech Stack:** FastAPI, SQLAlchemy async ORM, Pydantic, pytest, React, TypeScript, TanStack Query, Vitest.

---

### Task 1: Backend analytics contract

- [ ] Add API tests for aggregation, empty data, and teacher-only access.
- [ ] Run focused tests and confirm the endpoint is missing.
- [ ] Add schemas, aggregation service, and route.
- [ ] Re-run focused backend tests.

### Task 2: Teacher analytics page

- [ ] Add a UI test for metrics and student rows.
- [ ] Run focused test and confirm the page is missing.
- [ ] Add API types, page, route, navigation, and styles.
- [ ] Re-run focused frontend tests.

### Task 3: Verification

- [ ] Run focused backend API tests.
- [ ] Run frontend analytics test.
- [ ] Run frontend typecheck and production build.
- [ ] Review the diff for unrelated changes.
