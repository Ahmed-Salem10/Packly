import { useState } from "react";
import { api } from "../api/http";
import { messageFor } from "../lib/messages";

/** Asks for a new code for an address; the previous one stops working. */
export function useSendCode(email: string, onSent: () => void) {
  const [state, setState] = useState<{ sending: boolean; sent: boolean; error: string | null }>({
    sending: false,
    sent: false,
    error: null,
  });
  const send = async () => {
    setState({ sending: true, sent: false, error: null });
    try {
      await api.requestCode(email);
      setState({ sending: false, sent: true, error: null });
      onSent();
    } catch (e) {
      setState({ sending: false, sent: false, error: messageFor(e) });
    }
  };
  return { ...state, send, clear: () => { setState({ sending: false, sent: false, error: null }); } };
}
