/**
 * Unit tests for frontend utility functions.
 * These tests import the actual source files, generating real coverage data.
 */
import { describe, it, expect, beforeEach, afterEach, vi } from 'vitest';
import { formatRelativeTime } from '../utils/relativeTime.js';

describe('formatRelativeTime', () => {
  it('returns empty string for null', () => {
    expect(formatRelativeTime(null)).toBe('');
  });

  it('returns empty string for undefined', () => {
    expect(formatRelativeTime(undefined)).toBe('');
  });

  it('returns empty string for empty string', () => {
    expect(formatRelativeTime('')).toBe('');
  });

  it('returns "Just now" for very recent date', () => {
    const now = new Date().toISOString();
    expect(formatRelativeTime(now)).toBe('Just now');
  });

  it('returns minutes ago for ~5 minute old date', () => {
    const d = new Date(Date.now() - 5 * 60 * 1000).toISOString();
    const result = formatRelativeTime(d);
    expect(result).toMatch(/5 minutes ago/);
  });

  it('returns short minutes with short=true', () => {
    const d = new Date(Date.now() - 3 * 60 * 1000).toISOString();
    const result = formatRelativeTime(d, { short: true });
    expect(result).toMatch(/mins ago/);
  });

  it('returns hours ago for ~2 hour old date', () => {
    const d = new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString();
    const result = formatRelativeTime(d);
    expect(result).toMatch(/hours ago/);
  });

  it('returns days ago for ~2 day old date', () => {
    const d = new Date(Date.now() - 2 * 24 * 60 * 60 * 1000).toISOString();
    const result = formatRelativeTime(d);
    expect(result).toMatch(/days ago/);
  });

  it('handles UTC string without Z suffix', () => {
    const d = new Date(Date.now() - 10 * 60 * 1000);
    const noZ = d.toISOString().replace('Z', '');
    const result = formatRelativeTime(noZ);
    expect(result).toMatch(/ago/);
  });

  it('returns "Just now" for future dates (clock skew)', () => {
    const future = new Date(Date.now() + 5000).toISOString();
    expect(formatRelativeTime(future)).toBe('Just now');
  });

  it('returns "X seconds ago" for ~50s ago', () => {
    const d = new Date(Date.now() - 50000).toISOString();
    const result = formatRelativeTime(d);
    expect(result).toMatch(/seconds ago/);
  });
});
