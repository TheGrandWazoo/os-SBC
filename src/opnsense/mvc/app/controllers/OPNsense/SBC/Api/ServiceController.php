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

use OPNsense\Base\ApiMutableServiceControllerBase;
use OPNsense\Core\Backend;

/**
 * /api/sbc/service/{start,stop,restart,status,reconfigure}
 *
 * reconfigure renders the OPNsense/SBC templates, then starts, restarts or
 * stops the SBC depending on general.enabled (FR-SBC-SVC-0001), then
 * rebuilds cron so sbc_cron()'s jobs follow the settings (#173).
 */
class ServiceController extends ApiMutableServiceControllerBase
{
    protected static $internalServiceClass = '\OPNsense\SBC\SBC';
    protected static $internalServiceTemplate = 'OPNsense/SBC';
    protected static $internalServiceEnabled = 'general.enabled';
    protected static $internalServiceName = 'sbc';

    /**
     * The SBC registers firewall rules (sbc_firewall()); apply them with the
     * settings, including when the SBC is turned off.
     */
    protected function invokeFirewallReload()
    {
        return true;
    }

    /**
     * OPNsense reads the plugins' cron jobs only when cron is rebuilt, so
     * without this the hourly reload_tls job (sbc_cron(), ADR-SBC-0021 D-5)
     * appears or goes only at the next reboot (#173). Rebuild after every
     * Apply, as core does after its Trust settings: cheap, and right whether
     * or not the SBC started. Detached, so Apply does not wait on cron.
     */
    public function reconfigureAction()
    {
        $result = parent::reconfigureAction();
        if ($this->request->isPost()) {
            (new Backend())->configdRun('cron restart', true);
        }
        return $result;
    }
}
