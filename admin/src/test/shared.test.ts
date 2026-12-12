import { ApiError } from '@shared/services/api/errors';
import { markTimestampsUtc } from '@shared/services/api/timestamps';

describe('code shared with the mobile app', () => {
  it('reads zone-less timestamps as UTC', () => {
    expect(markTimestampsUtc({ at: '2026-12-08T23:17:41' }).at).toBe('2026-12-08T23:17:41Z');
  });
  it('builds API errors from a response body', () => {
    const e = ApiError.fromResponse(403, { error: 'Nope', code: 'STEP_UP_REQUIRED' });
    expect(e.serverCode).toBe('STEP_UP_REQUIRED');
  });
});
