import { Injectable } from '@angular/core';
import { Router } from '@angular/router';
import { finalize } from 'rxjs/operators';
import { LogService } from 'abp-ng2-module';
import { AppConsts } from '@shared/AppConsts';
import { UrlHelper } from '@shared/helpers/UrlHelper';
import { IdentitySessionService } from './identity-session.service';
import {
    AuthenticateModel,
    AuthenticateResultModel,
    TokenAuthServiceProxy,
} from '@shared/service-proxies/service-proxies';

@Injectable()
export class AppAuthService {
    authenticateModel: AuthenticateModel;
    rememberMe: boolean;

    constructor(
        private _tokenAuthService: TokenAuthServiceProxy,
        private _router: Router,
        private _identitySession: IdentitySessionService,
        private _logService: LogService
    ) {
        this.clear();
    }

    logout(reload?: boolean): void {
        const complete = () => {
            this._identitySession.clearTokens();
            if (reload !== false) {
                location.href = AppConsts.appBaseUrl;
            }
        };

        if (AppConsts.identitySessionRefreshEnabled) {
            this._identitySession.endSession().subscribe({
                next: result => {
                    complete();
                    if (result === 'endpoint-unavailable') {
                        this._logService.warn('[IdentitySession] Logout endpoint returned HTTP 404. Local credentials cleared only.');
                    }
                },
                error: () => abp.message.error(abp.localization.localize('InternalServerError', 'AbpWeb')),
            });
        } else {
            complete();
        }
    }

    authenticate(finallyCallback?: () => void): void {
        finallyCallback = finallyCallback || (() => { });

        this.authenticateModel.rememberClient = this.rememberMe;
        this._tokenAuthService
            .authenticate(this.authenticateModel)
            .pipe(
                finalize(() => {
                    this.authenticateModel.password = undefined;
                    finallyCallback();
                })
            )
            .subscribe((result: AuthenticateResultModel) => {
                this.processAuthenticateResult(result);
            });
    }

    private processAuthenticateResult(
        authenticateResult: AuthenticateResultModel
    ) {
        if (!authenticateResult?.accessToken) {
            this._logService.warn('Unexpected authenticateResult!');
            this._router.navigate(['account/login']);
            return;
        }

        this._identitySession.storeTokens(authenticateResult, this.rememberMe);

        let initialUrl = UrlHelper.initialUrl;
        if (initialUrl.indexOf('/login') > 0) {
            initialUrl = AppConsts.appBaseUrl;
        }

        location.href = initialUrl;
    }

    private clear(): void {
        this.authenticateModel = new AuthenticateModel();
        this.authenticateModel.rememberClient = false;
        this.rememberMe = false;
    }
}
