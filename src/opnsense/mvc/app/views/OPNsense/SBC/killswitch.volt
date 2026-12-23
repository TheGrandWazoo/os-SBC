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
 # Kill switch (FR-SBC-SEC-0014, DES-SBC-0004 section 6): a banner while
 # outbound trunk calls are blocked, and, for users whose ACL reaches
 # /api/sbc/settings/outbound_block (canBlock), a button to turn it on or off.
 # Included by the settings page and the live calls page. The state shown is
 # Kamailio's own (outbound_block in /api/sbc/live/trunks), not the saved
 # setting: the two differ only while Kamailio is stopped.
 #}
<script>
    window.sbcKillSwitch = (function () {
        const canBlock = {{ canBlock ? 'true' : 'false' }};
        let current = null;

        // up: Kamailio answered. Up with no state means it has no sbcctl
        // table: it started before the kill switch was installed, and needs
        // a restart (DES-SBC-0001 section 2.1).
        function show(block, up) {
            current = block === true ? true : (block === false ? false : null);
            $('#sbc_block_banner').toggle(current === true);
            const $btn = $('#sbc_block_button');
            $btn.toggle(canBlock && current !== null);
            $btn.toggleClass('btn-danger', current === false).toggleClass('btn-default', current === true);
            $btn.text(current === true ? "{{ lang._('Allow outbound calls') }}" : "{{ lang._('Block outbound calls') }}");
            $('#sbc_block_unknown').toggle(current === null && !up);
            $('#sbc_block_restart').toggle(current === null && !!up);
        }

        function refresh() {
            ajaxGet('/api/sbc/live/trunks', {}, function (data) {
                const up = !!(data && data.status === 'ok');
                show(up ? data.outbound_block : null, up);
            });
        }

        $(document).ready(function () {
            $('#sbc_block_button').click(function () {
                const state = current === true ? 'off' : 'on';
                const message = state === 'on'
                    ? "{{ lang._('Block every outbound call to your carriers now? Emergency numbers still go out. Calls already up are not ended.') }}"
                    : "{{ lang._('Allow outbound calls to your carriers again?') }}";
                stdDialogConfirm("{{ lang._('Outbound kill switch') }}", message,
                    "{{ lang._('Yes') }}", "{{ lang._('Cancel') }}", function () {
                        ajaxCall('/api/sbc/settings/outbound_block', {'state': state}, function (data) {
                            if (!data || data.status !== 'ok') {
                                BootstrapDialog.alert("{{ lang._('The kill switch was not changed.') }}");
                            } else if (!data.applied) {
                                BootstrapDialog.alert("{{ lang._('Saved. The SBC is not running, so it takes effect when the SBC starts.') }}");
                            }
                            refresh();
                        });
                    });
            });
        });

        return {show: show, refresh: refresh};
    })();
</script>

<div id="sbc_block_banner" class="alert alert-danger" role="alert" style="display: none;">
    <strong>{{ lang._('Outbound calls are blocked.') }}</strong>
    {{ lang._('The kill switch is on: calls to your carriers are refused, except emergency numbers.') }}
</div>
<p>
    <button id="sbc_block_button" type="button" class="btn btn-danger" style="display: none;"></button>
    <span id="sbc_block_unknown" class="text-muted" style="display: none;">{{ lang._('Outbound kill switch: state unknown while the SBC is not running.') }}</span>
    <span id="sbc_block_restart" class="text-muted" style="display: none;">{{ lang._('Outbound kill switch: restart the SBC to use the kill switch.') }}</span>
</p>
