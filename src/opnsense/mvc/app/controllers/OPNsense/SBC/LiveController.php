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

namespace OPNsense\SBC;

use OPNsense\Core\ACL;

/**
 * Services > SBC > Live calls: live calls, load and bans (DES-SBC-0003).
 * Read-only; the read-only ACL page-services-sbc-live opens this page and
 * /api/sbc/live/* only. The kill-switch button (DES-SBC-0004 section 6) is
 * shown only to users whose ACL reaches its endpoint; the endpoint checks
 * that again. So is the Restart now button of the restart notice
 * (DES-SBC-0001 section 2.1).
 */
class LiveController extends \OPNsense\Base\IndexController
{
    public function indexAction()
    {
        $acl = new ACL();
        $this->view->canBlock = $acl->isPageAccessible(
            $this->getUserName(),
            '/api/sbc/settings/outbound_block'
        );
        // Restart now, on the restart-pending notice (DES-SBC-0001 2.1).
        $this->view->canRestart = $acl->isPageAccessible(
            $this->getUserName(),
            '/api/sbc/service/restart'
        );
        $this->view->pick('OPNsense/SBC/live');
    }
}
