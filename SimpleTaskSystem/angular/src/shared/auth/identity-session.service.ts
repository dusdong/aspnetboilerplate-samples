import { HttpBackend, HttpClient, HttpErrorResponse, HttpInterceptorFn, HttpResponse } from '@angular/common/http';
import { Injectable } from '@angular/core';
import { LogService, RefreshTokenService, TokenService, UtilsService } from 'abp-ng2-module';
import { defer, Observable, of, TimeoutError } from 'rxjs';
import { catchError, finalize, map, tap, timeout } from 'rxjs/operators';
import { AppConsts } from '@shared/AppConsts';
import { observeIdentitySession } from './identity-session-observation';

const sessionHeader = 'X-SimpleTaskSystem-Identity-Session';

interface SessionTokens {
    accessToken: string;
    encryptedAccessToken: string;
    expireInSeconds: number;
}

type SessionEndResult = 'confirmed' | 'endpoint-unavailable';

interface RefreshedSession extends SessionTokens {
    isPersistent: boolean;
}

export const prepareIdentitySessionLogin: HttpInterceptorFn = (request, next) => {
    if (AppConsts.identitySessionRefreshEnabled &&
        request.method === 'POST' &&
        request.url === `${AppConsts.remoteServiceBaseUrl}/api/TokenAuth/Authenticate`) {
        return next(request.clone({
            withCredentials: true,
            headers: request.headers.delete('Authorization').set(sessionHeader, '1'),
        }));
    }

    return next(request);
};

@Injectable({ providedIn: 'root' })
export class IdentitySessionService extends RefreshTokenService {
    private readonly sessionClient: HttpClient;
    private signingOut = false;
    private sessionGeneration = 0;

    constructor(
        backend: HttpBackend,
        private readonly tokenService: TokenService,
        private readonly utilsService: UtilsService,
        private readonly logService: LogService
    ) {
        super();
        this.sessionClient = new HttpClient(backend);
    }

    tryAuthWithRefreshToken(): Observable<boolean> {
        observeIdentitySession('refresh-call');
        if (!AppConsts.identitySessionRefreshEnabled || this.signingOut) {
            return of(false).pipe(tap(() => observeIdentitySession('refresh-false')));
        }

        const generation = this.sessionGeneration;
        return this.post<RefreshedSession>('Refresh').pipe(
            map(({ body: session }) => {
                if (generation !== this.sessionGeneration) {
                    return false;
                }

                try {
                    this.storeTokens(session, session.isPersistent);
                    return true;
                } catch {
                    this.logService.error('[IdentitySession] Refresh could not store browser credentials.');
                    this.clearTokensAfterRefresh();
                    return false;
                }
            }),
            catchError(error => {
                if (error instanceof HttpErrorResponse && error.status === 401) {
                    if (generation === this.sessionGeneration) {
                        this.clearTokensAfterRefresh();
                    }
                } else if (!(error instanceof HttpErrorResponse && error.status === 404)) {
                    this.logRefreshRequestFailure(error);
                }

                return of(false);
            }),
            tap(renewed => observeIdentitySession(renewed ? 'refresh-true' : 'refresh-false'))
        );
    }

    endSession(): Observable<SessionEndResult> {
        this.sessionGeneration++;
        this.signingOut = true;
        return this.post<void>('Logout').pipe(
            map(response => {
                if (response.status !== 204) {
                    throw new Error('Identity session logout did not acknowledge the request.');
                }

                return 'confirmed' as const;
            }),
            catchError(error => {
                if (error instanceof HttpErrorResponse && error.status === 404) {
                    return of('endpoint-unavailable' as const);
                }

                throw error;
            }),
            finalize(() => this.signingOut = false)
        );
    }

    storeTokens(tokens: SessionTokens, rememberMe: boolean): void {
        const tokenExpireDate = rememberMe
            ? new Date(Date.now() + 1000 * tokens.expireInSeconds)
            : undefined;

        this.tokenService.setToken(tokens.accessToken, tokenExpireDate);
        this.utilsService.setCookieValue(
            AppConsts.authorization.encryptedAuthTokenName,
            tokens.encryptedAccessToken,
            tokenExpireDate,
            abp.appPath
        );
    }

    clearTokens(): void {
        abp.auth.clearToken();
        abp.utils.deleteCookie(AppConsts.authorization.encryptedAuthTokenName, abp.appPath);
    }

    private clearTokensAfterRefresh(): void {
        try {
            this.clearTokens();
        } catch {
            this.logService.error('[IdentitySession] Refresh could not clear browser credentials.');
        }
    }

    private logRefreshRequestFailure(error: unknown): void {
        if (error instanceof HttpErrorResponse) {
            const reason = error.status === 0 ? 'transport error' : `HTTP ${error.status}`;
            this.logService.error(`[IdentitySession] Refresh request failed (${reason}).`);
        } else if (error instanceof TimeoutError) {
            this.logService.error('[IdentitySession] Refresh request timed out.');
        } else {
            this.logService.error('[IdentitySession] Refresh request failed unexpectedly.');
        }
    }

    private post<T>(action: 'Refresh' | 'Logout'): Observable<HttpResponse<T>> {
        return defer(() => {
            const headers: Record<string, string> = { [sessionHeader]: '1' };
            const tenantId = abp.multiTenancy.getTenantIdCookie();
            if (tenantId) {
                headers['Abp.TenantId'] = String(tenantId);
            }

            return this.sessionClient.post<T>(
                `${AppConsts.remoteServiceBaseUrl}/api/TokenAuth/Session/${action}`,
                null,
                { headers, withCredentials: true, observe: 'response' }
            );
        }).pipe(timeout(10000));
    }
}
