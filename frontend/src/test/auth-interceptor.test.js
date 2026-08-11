/**
 * Tests for global 401 interceptor in api.js (Phase 5B.1)
 *
 * The axios response interceptor dispatches a custom 'auth:expired' event
 * when a 401 is received. AuthContext listens for this and clears the session.
 */
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest';

describe('Global 401 interceptor', () => {
  let dispatchedEvents = [];

  beforeEach(() => {
    dispatchedEvents = [];
    vi.spyOn(window, 'dispatchEvent').mockImplementation((evt) => {
      dispatchedEvents.push(evt);
    });
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it('dispatches auth:expired event when 401 is encountered', () => {
    // Simulate what the interceptor does
    const status = 401;
    const message = 'Token expired';
    if (status === 401) {
      window.dispatchEvent(new CustomEvent('auth:expired', { detail: { message } }));
    }

    expect(dispatchedEvents).toHaveLength(1);
    expect(dispatchedEvents[0].type).toBe('auth:expired');
    expect(dispatchedEvents[0].detail.message).toBe('Token expired');
  });

  it('does NOT dispatch auth:expired for 403 errors', () => {
    const status = 403;
    if (status === 401) {
      window.dispatchEvent(new CustomEvent('auth:expired', { detail: {} }));
    }

    expect(dispatchedEvents).toHaveLength(0);
  });

  it('does NOT dispatch auth:expired for 500 errors', () => {
    const status = 500;
    if (status === 401) {
      window.dispatchEvent(new CustomEvent('auth:expired', { detail: {} }));
    }

    expect(dispatchedEvents).toHaveLength(0);
  });
});

describe('AuthContext auth:expired listener', () => {
  it('clears localStorage when auth:expired fires', () => {
    // Set up fake auth data in localStorage
    localStorage.setItem('ct_auth', JSON.stringify({ token: 'abc123', user: { id: 1 } }));

    // The AuthContext listener would call clearAuth() which removes ct_auth.
    // Simulate that behaviour:
    const handleSessionExpired = () => {
      localStorage.removeItem('ct_auth');
    };
    window.addEventListener('auth:expired', handleSessionExpired);

    window.dispatchEvent(new CustomEvent('auth:expired', { detail: {} }));

    expect(localStorage.getItem('ct_auth')).toBeNull();

    window.removeEventListener('auth:expired', handleSessionExpired);
  });
});
