/*
 * Copyright (C) 2026 KSA Technologies, LLC
 * All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions are met:
 *
 * 1. Redistributions of source code must retain the above copyright notice,
 *    this list of conditions and the following disclaimer.
 *
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 *
 * THIS SOFTWARE IS PROVIDED ``AS IS'' AND ANY EXPRESS OR IMPLIED WARRANTIES,
 * INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY
 * AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE
 * AUTHOR BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY,
 * OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF
 * SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS
 * INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN
 * CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE)
 * ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE
 * POSSIBILITY OF SUCH DAMAGE.
 */

/*
 * Dashboard widget for os-sbc (DES-SBC-0003 section 7, FR-SBC-MON-0003).
 * BaseTableWidget inserts cell values as HTML, so this widget shows only
 * numbers and its own translated words, never text that came from SIP.
 */
export default class SBC extends BaseTableWidget {
    constructor() {
        super();
    }

    getGridOptions() {
        return {
            sizeToContent: 650
        };
    }

    getMarkup() {
        const $table = this.createTable('sbc-table', {
            headerPosition: 'left'
        });
        return $('<div></div>').append($table);
    }

    status(value) {
        return value === 'running'
            ? `<i class="fa fa-check-circle fa-fw text-success"></i> ${this.translations.running}`
            : `<i class="fa fa-times-circle fa-fw text-danger"></i> ${this.translations.stopped}`;
    }

    async onWidgetTick() {
        const data = await this.ajaxCall('/api/sbc/live/stats');
        if (!data || data.status !== 'ok') {
            $('#sbc-table').html(`<a href="/ui/sbc">${this.translations.unavailable}</a>`);
            return;
        }
        if (!this.dataChanged('sbc-stats', data)) {
            return;
        }
        const stats = data.stats || {};
        const number = (value) => Number.isFinite(Number(value)) ? Number(value) : 0;
        this.updateTable('sbc-table', [
            [this.translations.kamailio, this.status(data.kamailio)],
            [this.translations.rtpproxy, this.status(data.rtpproxy)],
            [this.translations.calls, number(stats.active_calls)],
            [this.translations.relay, number(stats.relay_sessions)],
            [this.translations.bans, number(stats.banned_sources)]
        ]);
    }
}
