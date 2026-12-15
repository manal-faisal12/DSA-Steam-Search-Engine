// useDebouncedValue: returns `value` only after it has stopped changing for `delayMs`.
// Why: the search box would otherwise call the server on every keystroke; waiting ~120 ms
// after the last key keeps autocomplete smooth and avoids useless requests.
// The cleanup function cancels the pending timer if the value changes again first.
import { useEffect, useState } from "react";

export function useDebouncedValue(value, delayMs) {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => setDebounced(value), delayMs);
    return () => clearTimeout(timer);
  }, [value, delayMs]);
  return debounced;
}
