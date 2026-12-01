import { HttpClient, provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { fakeAsync, TestBed, tick } from '@angular/core/testing';
import { LogService, TokenService, UtilsService } from 'abp-ng2-module';
import { AppAuthService } from './app-auth.service';
import { AppConsts } from '@shared/AppConsts';
import { IdentitySessionService, prepareIdentitySessionLogin } from './identity-session.service';

describe('IdentitySessionService', () => {
    const baseUrl = 'https://localhost:44311';
    let session: IdentitySessionService;
    let http: HttpTestingController;
    let tokenService: jasmine.SpyObj<TokenService>;
    let utilsService: jasmine.SpyObj<UtilsService>;
    let logService: jasmine.SpyObj<LogService>;

    beforeEach(() => {
        tokenService = jasmine.createSpyObj('TokenService', ['setToken']);
        utilsService = jasmine.createSpyObj('UtilsService', ['setCookieValue']);
        logService = jasmine.createSpyObj('LogService', ['error', 'warn']);
        TestBed.configureTestingModule({
            providers: [
                provideHttpClient(withInterceptors([prepareIdentitySessionLogin])),
                provideHttpClientTesting(),
                { provide: TokenService, useValue: tokenService },
                { provide: UtilsService, useValue: utilsService },
                { provide: LogService, useValue: logService },
            ],
        });

        AppConsts.remoteServiceBaseUrl = baseUrl;
        AppConsts.identitySessionRefreshEnabled = true;
        session = TestBed.inject(IdentitySessionService);
        http = TestBed.inject(HttpTestingController);
    });

    afterEach(() => {
        http.verify();
        AppConsts.identitySessionRefreshEnabled = false;
        AppConsts.remoteServiceBaseUrl = undefined;
    });

    it('returns false without a request when disabled', () => {
        AppConsts.identitySessionRefreshEnabled = false;
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        expect(result).toBeFalse();
    });

    it('requests a new credential without a bearer and stores both tokens before success', () => {
        spyOn(abp.multiTenancy, 'getTenantIdCookie').and.returnValue(7);
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        const request = http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh');
        expect(request.request.method).toBe('POST');
        expect(request.request.withCredentials).toBeTrue();
        expect(request.request.headers.has('Authorization')).toBeFalse();
        expect(request.request.headers.get('Abp.TenantId')).toBe('7');
        expect(request.request.headers.get('X-SimpleTaskSystem-Identity-Session')).toBe('1');
        expect(request.request.body).toBeNull();
        request.flush({ accessToken: 'test-access', encryptedAccessToken: 'test-signalr', expireInSeconds: 60, isPersistent: true });
        expect(result).toBeTrue();
        expect(tokenService.setToken).toHaveBeenCalledOnceWith('test-access', jasmine.any(Date));
        expect(utilsService.setCookieValue).toHaveBeenCalledOnceWith(
            'enc_auth_token', 'test-signalr', jasmine.any(Date), abp.appPath);
    });

    it('drops a renewal result already in flight when logout starts', () => {
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        const refresh = http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh');
        session.endSession().subscribe();
        const logout = http.expectOne(baseUrl + '/api/TokenAuth/Session/Logout');
        expect(logout.request.withCredentials).toBeTrue();
        expect(logout.request.headers.has('Authorization')).toBeFalse();
        logout.flush(null, { status: 204, statusText: 'No Content' });
        refresh.flush({ accessToken: 'test-access', encryptedAccessToken: 'test-signalr', expireInSeconds: 60, isPersistent: false });
        expect(result).toBeFalse();
        expect(tokenService.setToken).not.toHaveBeenCalled();
    });

    it('clears expired browser credentials after HTTP 401 and emits false', () => {
        spyOn(session, 'clearTokens');
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh')
            .flush(null, { status: 401, statusText: 'Unauthorized' });
        expect(result).toBeFalse();
        expect(session.clearTokens).toHaveBeenCalledTimes(1);
        expect(logService.error).not.toHaveBeenCalled();
    });

    it('diagnoses HTTP refresh failures without logging the error body', () => {
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh')
            .flush('test-response-content', { status: 503, statusText: 'Service Unavailable' });
        expect(result).toBeFalse();
        expect(logService.error).toHaveBeenCalledOnceWith('[IdentitySession] Refresh request failed (HTTP 503).');
    });

    it('diagnoses transport failures without logging the request', () => {
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh').error(new ProgressEvent('error'));
        expect(result).toBeFalse();
        expect(logService.error).toHaveBeenCalledOnceWith('[IdentitySession] Refresh request failed (transport error).');
    });

    it('diagnoses a refresh timeout and emits false', fakeAsync(() => {
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        const request = http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh');
        tick(10001);
        expect(request.cancelled).toBeTrue();
        expect(result).toBeFalse();
        expect(logService.error).toHaveBeenCalledOnceWith('[IdentitySession] Refresh request timed out.');
    }));

    it('cleans up a failed credential write and diagnoses only the storage stage', () => {
        spyOn(session, 'clearTokens');
        utilsService.setCookieValue.and.throwError('test-storage-error-content');
        let result: boolean;
        session.tryAuthWithRefreshToken().subscribe(value => result = value);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Refresh')
            .flush({ accessToken: 'test-access', encryptedAccessToken: 'test-signalr', expireInSeconds: 60, isPersistent: false });
        expect(result).toBeFalse();
        expect(session.clearTokens).toHaveBeenCalledTimes(1);
        expect(logService.error).toHaveBeenCalledOnceWith('[IdentitySession] Refresh could not store browser credentials.');
    });

    it('clears local credentials when logout reports an unavailable endpoint', () => {
        spyOn(session, 'clearTokens');
        const auth = new AppAuthService(null, null, session, logService);
        auth.logout(false);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Logout')
            .flush(null, { status: 404, statusText: 'Not Found' });
        expect(session.clearTokens).toHaveBeenCalledTimes(1);
        expect(logService.warn).toHaveBeenCalledOnceWith('[IdentitySession] Logout endpoint returned HTTP 404. Local credentials cleared only.');
    });

    it('requires HTTP 204 before treating logout as confirmed', () => {
        const error = jasmine.createSpy('logoutError');
        const next = jasmine.createSpy('logoutResult');
        session.endSession().subscribe({ next, error });
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Logout').flush({});
        expect(error).toHaveBeenCalledTimes(1);
        expect(next).not.toHaveBeenCalled();
    });

    it('keeps local credentials after a failed logout response', () => {
        spyOn(session, 'clearTokens');
        spyOn(abp.message, 'error');
        const auth = new AppAuthService(null, null, session, logService);
        auth.logout(false);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Logout')
            .flush(null, { status: 503, statusText: 'Service Unavailable' });
        expect(session.clearTokens).not.toHaveBeenCalled();
        expect(abp.message.error).toHaveBeenCalledTimes(1);
    });

    it('keeps local credentials when the logout request cannot reach the host', () => {
        spyOn(session, 'clearTokens');
        spyOn(abp.message, 'error');
        const auth = new AppAuthService(null, null, session, logService);
        auth.logout(false);
        http.expectOne(baseUrl + '/api/TokenAuth/Session/Logout').error(new ProgressEvent('error'));
        expect(session.clearTokens).not.toHaveBeenCalled();
        expect(abp.message.error).toHaveBeenCalledTimes(1);
    });

    it('adds credentials and the session marker only to opted-in login', () => {
        const url = baseUrl + '/api/TokenAuth/Authenticate';
        const client = TestBed.inject(HttpClient);
        client.post(url, {}, { headers: { Authorization: 'Bearer prior-test' } }).subscribe();
        const enabled = http.expectOne(url);
        expect(enabled.request.withCredentials).toBeTrue();
        expect(enabled.request.headers.get('X-SimpleTaskSystem-Identity-Session')).toBe('1');
        expect(enabled.request.headers.has('Authorization')).toBeFalse();
        enabled.flush({});

        AppConsts.identitySessionRefreshEnabled = false;
        client.post(url, {}).subscribe();
        const disabled = http.expectOne(url);
        expect(disabled.request.withCredentials).toBeFalse();
        expect(disabled.request.headers.has('X-SimpleTaskSystem-Identity-Session')).toBeFalse();
        disabled.flush({});
    });
});
