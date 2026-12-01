type SessionObservation =
    | 'query-subscribe'
    | 'query-next'
    | 'query-complete'
    | 'query-error'
    | 'refresh-call'
    | 'refresh-true'
    | 'refresh-false';

// 维护验收页显式开启时才发送通知。事件仅包含固定类别，不包含业务结果或凭据。
export function observeIdentitySession(observation: SessionObservation): void {
    if (document.documentElement.hasAttribute('data-identity-session-observation')) {
        document.dispatchEvent(new CustomEvent('simple-task-session-observation', { detail: observation }));
    }
}
