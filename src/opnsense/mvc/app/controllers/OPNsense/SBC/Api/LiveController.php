<?php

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

namespace OPNsense\SBC\Api;

use OPNsense\Base\ApiControllerBase;
use OPNsense\Core\Backend;

/**
 * /api/sbc/live/{calls,stats,bans,trunks,sources}: the live view
 * (DES-SBC-0003, DES-SBC-0004 sections 8 and 11), and /api/sbc/live/restart_status: whether the
 * running SBC is older than its files, after an upgrade (DES-SBC-0001
 * section 2.1).
 *
 * Read-only. Each action runs one fixed configd action without parameters;
 * the helper (live.py) talks to Kamailio and rtpproxy and has already
 * trimmed everything a caller can write in a SIP header (THR-SBC-0027).
 * The read-only ACL page-services-sbc-live covers these, not settings or
 * service control (FR-SBC-SEC-0010).
 */
class LiveController extends ApiControllerBase
{
    /**
     * @param string $action one of the fixed words below, never user input
     * @return array the helper's JSON, or an error status
     */
    private function live($action)
    {
        return $this->helper('sbc live ' . $action);
    }

    /**
     * @param string $command a fixed configd command, never user input
     * @return array the helper's JSON, or an error status
     */
    private function helper($command)
    {
        $output = (new Backend())->configdRun($command);
        $data = json_decode((string)$output, true);
        if (!is_array($data) || !isset($data['status'])) {
            return ['status' => 'no answer from the live-view helper'];
        }
        return $data;
    }

    public function callsAction()
    {
        return $this->live('calls');
    }

    public function statsAction()
    {
        return $this->live('stats');
    }

    public function bansAction()
    {
        return $this->live('bans');
    }

    public function trunksAction()
    {
        return $this->live('trunks');
    }

    public function sourcesAction()
    {
        return $this->live('sources');
    }

    /**
     * Read-only, like the rest of the live view: the restart itself is
     * /api/sbc/service/restart, which needs the full Services: SBC ACL.
     */
    public function restartStatusAction()
    {
        return $this->helper('sbc restart_status');
    }
}
