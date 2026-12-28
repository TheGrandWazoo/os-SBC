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

/**
 * Services > SBC > Settings
 */
class IndexController extends \OPNsense\Base\IndexController
{
    public function indexAction()
    {
        // This page needs the full Services: SBC ACL, which reaches the
        // kill-switch endpoint too (DES-SBC-0004 section 6).
        $this->view->canBlock = true;
        // And the service endpoints, for Restart now (DES-SBC-0001 2.1).
        $this->view->canRestart = true;
        // Tabs General, Trunks, Security and Dialling (#153, RES-SBC-0011
        // F-23 to F-28): three forms on the one settings model.
        $this->view->generalForm = $this->getForm('general');
        $this->view->securityForm = $this->getForm('security');
        $this->view->diallingForm = $this->getForm('dialling');
        $this->view->formDialogTrunk = $this->getForm('dialogTrunk');
        $this->view->formGridTrunk = $this->getFormGrid('dialogTrunk');
        $this->view->pick('OPNsense/SBC/index');
    }
}
