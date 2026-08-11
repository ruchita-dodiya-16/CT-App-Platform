/**
 * React Hooks for API calls
 *
 * Custom hooks that wrap API calls with loading, error, and data state.
 */

import { useState, useEffect, useCallback } from 'react';

/**
 * Generic API hook
 */
export const useAPI = (apiFunction, dependencies = []) => {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const fetchData = useCallback(async (options = {}) => {
    const { silent = false, clearError = true, throwOnError = false } = options;
    try {
      if (!silent) {
        setLoading(true);
      }
      if (clearError) {
        setError(null);
      }
      const result = await apiFunction();
      setData(result);
      return result;
    } catch (err) {
      if (!silent) {
        setError(err.message);
      }
      if (throwOnError) {
        throw err;
      }
      return null;
    } finally {
      if (!silent) {
        setLoading(false);
      }
    }
  }, dependencies);

  useEffect(() => {
    fetchData();
  }, [fetchData]);

  return { data, loading, error, refetch: fetchData };
};
