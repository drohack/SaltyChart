import { apiFetch } from './remote';

/** What `POST /api/admin/users/test-email` answers. */
export interface TestEmailReply {
  ok: boolean;
  sentTo?: string;
  error?: string;
}

/**
 * Send the test email to the signed-in admin's own address - the "Send test
 * email" button on /admin/users and /admin/status. Never retried: it sends
 * mail. Resolves to the server's reply, or null when the body was not JSON;
 * rejects when there was no answer to read (timeout, network, 5xx). Each page
 * words the result itself.
 */
export async function sendTestEmail(token: string | null, label: string): Promise<TestEmailReply | null> {
  const res = await apiFetch('/api/admin/users/test-email', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}` },
    body: JSON.stringify({}),
  }, { timeoutMs: 30_000, retries: 0, label });
  return res.json().catch(() => null);
}
