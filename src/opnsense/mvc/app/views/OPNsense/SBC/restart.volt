{#
 # Copyright (C) 2026 KSA Technologies, LLC
 # All rights reserved.
 #
 # Redistribution and use in source and binary forms, with or without
 # modification, are permitted provided that the following conditions are met:
 #
 # 1. Redistributions of source code must retain the above copyright notice,
 #    this list of conditions and the following disclaimer.
 #
 # 2. Redistributions in binary form must reproduce the above copyright
 #    notice, this list of conditions and the following disclaimer in the
 #    documentation and/or other materials provided with the distribution.
 #
 # THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 # INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 # AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 # AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 # OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 # SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 # INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 # CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 # ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 # POSSIBILITY OF SUCH DAMAGE.
 #}

{#
 # Restart notice (FR-SBC-SVC-0003, ADR-SBC-0016, DES-SBC-0001 section 2.1):
 # shown while the running SBC is older than its files on disk, usually after
 # an upgrade. While a restart is pending, the SBC restarts on its own once
 # no calls are up. Restart now is shown only to users whose ACL reaches
 # /api/sbc/service/restart (canRestart); the live page's read-only users see
 # the notice only. Included by the settings page and the live calls page;
 # polls every 30 seconds while the page is visible.
 #}
<script>
    window.sbcRestart = (function () {
        const canRestart = {{ canRestart ? 'true' : 'false' }};
        const POLL_MS = 30000;
        let calls = null;
        let timer = null;

        function show(data) {
            const stale = !!(data && data.status === 'ok' && data.stale);
            calls = stale && Number.isInteger(data.calls) ? data.calls : null;
            let text = '';
            if (stale && data.pending) {
                text = calls === null
                    ? "{{ lang._('The SBC was upgraded. It restarts on its own when no calls are up.') }}"
                    : "{{ lang._('The SBC was upgraded. It restarts on its own when no calls are up. Calls up now: %s.') }}".replace('%s', calls);
            } else if (stale) {
                text = "{{ lang._('The SBC is running an older configuration. Restart it to load the new one.') }}";
            }
            $('#sbc_restart_text').text(text);
            $('#sbc_restart_notice').toggle(stale);
            $('#sbc_restart_button').toggle(stale && canRestart);
        }

        function refresh() {
            clearTimeout(timer);
            if (!document.hidden) {
                ajaxGet('/api/sbc/live/restart_status', {}, show);
            }
            timer = setTimeout(refresh, POLL_MS);
        }

        $(document).ready(function () {
            $('#sbc_restart_button').click(function () {
                const message = calls
                    ? "{{ lang._('Restart the SBC now? Calls up now: %s. They are ended: both sides hang up.') }}".replace('%s', calls)
                    : "{{ lang._('Restart the SBC now? Any call that is up is ended: both sides hang up.') }}";
                stdDialogConfirm("{{ lang._('Restart the SBC') }}", message,
                    "{{ lang._('Restart') }}", "{{ lang._('Cancel') }}", function () {
                        $('#sbc_restart_button').prop('disabled', true);
                        ajaxCall('/api/sbc/service/restart', {}, function () {
                            $('#sbc_restart_button').prop('disabled', false);
                            if (typeof updateServiceControlUI === 'function') {
                                updateServiceControlUI('sbc');
                            }
                            if (window.sbcKillSwitch) {
                                window.sbcKillSwitch.refresh();
                            }
                            refresh();
                        });
                    });
            });
            document.addEventListener('visibilitychange', function () {
                if (!document.hidden) {
                    refresh();
                }
            });
            refresh();
        });

        return {refresh: refresh};
    })();
</script>

<div id="sbc_restart_notice" class="alert alert-warning" role="status" style="display: none;">
    <span id="sbc_restart_text"></span>
    <button id="sbc_restart_button" type="button" class="btn btn-xs btn-warning" style="display: none; margin-left: 1em;">{{ lang._('Restart now') }}</button>
</div>
