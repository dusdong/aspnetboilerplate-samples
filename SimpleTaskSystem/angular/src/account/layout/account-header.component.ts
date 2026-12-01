import { Component, ChangeDetectionStrategy } from '@angular/core';

@Component({
  standalone: false,
  selector: 'account-header',
  templateUrl: './account-header.component.html',
  changeDetection: ChangeDetectionStrategy.OnPush
})
export class AccountHeaderComponent {}
