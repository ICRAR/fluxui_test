"""Page-level styles for the NiceGUI viewer."""

VIEWER_STYLES = r"""
            <style>
              :root {
                --q-primary: #8D5B4C !important;
              }
              html, body, #q-app, .q-layout {
                height: 100dvh;
                max-height: 100dvh;
                overflow: hidden !important;
                color: #111111;
                background: #ffffff;
              }
              .q-page-container {
                height: 100dvh !important;
                max-height: 100dvh !important;
                min-height: 0 !important;
                overflow: hidden !important;
                padding: 0 !important;
                padding-top: 64px !important;
              }
              .q-page {
                height: calc(100dvh - 64px) !important;
                max-height: calc(100dvh - 64px) !important;
                min-height: 0 !important;
                overflow: hidden !important;
                padding: 0 !important;
              }
              .nicegui-content {
                height: 100% !important;
                min-height: 0 !important;
                overflow: hidden !important;
                padding: 0 !important;
              }
              button.q-btn.fluxui-primary-button {
                background: #8D5B4C !important;
                color: #ffffff !important;
              }
              button.q-btn.fluxui-primary-button:hover {
                background: #5A2A27 !important;
              }
              .q-splitter__separator {
                color: #5C4742;
              }
              button.q-btn.bg-primary {
                background: #8D5B4C !important;
              }
              button.q-btn.text-primary {
                color: #8D5B4C !important;
              }
              .q-btn--outline .q-focus-helper,
              .q-btn--outline .q-btn__content {
                color: #8D5B4C;
              }
              .q-checkbox__inner--truthy,
              .q-checkbox__inner--indet {
                color: #8D5B4C;
              }
              input[type="date"]::-webkit-calendar-picker-indicator,
              input[type="datetime-local"]::-webkit-calendar-picker-indicator {
                filter: invert(39%) sepia(15%) saturate(1166%)
                  hue-rotate(328deg) brightness(91%) contrast(87%);
                cursor: pointer;
              }
              .q-table thead th {
                color: #5C4742;
                background: #C4BBAF !important;
              }
              .qc-summary-table .q-table th,
              .qc-summary-table .q-table td {
                padding: 3px 4px;
                font-size: 11px;
              }
              .qc-summary-table .q-table th:nth-child(1),
              .qc-summary-table .q-table td:nth-child(1) {
                width: 34%;
              }
              .qc-summary-table .q-table th,
              .qc-summary-table .q-table td:not(:first-child) {
                text-align: left;
                white-space: nowrap;
              }
              .qc-summary-table .q-table td:first-child {
                text-align: left !important;
              }
              .qc-summary-table .q-table th:first-child {
                text-align: left !important;
              }
              .compact-check-group {
                overflow: visible;
                position: relative;
                z-index: 0;
                isolation: isolate;
              }
              .compact-check-group
                > .q-expansion-item__container
                > .q-item {
                min-height: 36px;
                padding: 2px 12px;
                position: relative;
                background: color-mix(in srgb, #A5978B 43%, white);
                color: #5C4742;
              }
              .compact-check-group .q-item__label {
                max-width: 170px;
                overflow: hidden;
                white-space: nowrap;
                text-overflow: ellipsis;
              }
              .compact-check-group .q-item__label--caption {
                position: absolute;
                left: 228px;
                top: 50%;
                transform: translateY(-50%);
                max-width: none;
                overflow: visible;
                color: #5C4742;
                font-size: 12px;
                font-weight: 500;
                line-height: 20px;
              }
              .compact-check-group .q-field--dense .q-field__control,
              .compact-check-group .q-field--dense .q-field__marginal {
                height: 34px;
                min-height: 34px;
              }
              .compact-check-group .q-card {
                box-shadow: none;
                border: 0 !important;
                border-radius: 0 !important;
                width: calc(100% - 2px);
                margin: 0 1px;
                box-sizing: border-box;
                background: color-mix(in srgb, #C4BBAF 42%, white) !important;
                margin-left: 1px !important;
                margin-right: 1px !important;
              }
              .compact-check-group .q-card:nth-of-type(even) {
                background: color-mix(in srgb, #A5978B 14%, white) !important;
              }
              .compact-check-group .q-btn--round.q-btn--dense {
                width: 28px;
                min-width: 28px;
                height: 28px;
                min-height: 28px;
                padding: 0;
              }
              .compact-check-group .q-expansion-item__content {
                padding-top: 0 !important;
              }
              .compact-check-group .nicegui-expansion-content {
                padding: 0 !important;
                gap: 0 !important;
              }
              .compact-check-group .q-item__section--side:last-child {
                order: -1;
                padding-left: 0;
                padding-right: 8px;
                width: 32px;
                min-width: 32px;
              }
              .compact-check-group .q-card > .row:nth-child(2) {
                padding-left: 32px;
              }
              .compact-check-group .q-card > div:nth-child(2) {
                padding-left: 32px;
                min-width: 0;
                overflow: hidden;
                white-space: nowrap;
                text-overflow: ellipsis;
              }
              .compact-check-group .config-input .q-field__label {
                padding-bottom: 3px;
              }
            </style>
            """
