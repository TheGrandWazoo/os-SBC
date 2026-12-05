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

use OPNsense\Base\ApiMutableModelControllerBase;

/**
 * /api/sbc/settings/get and /api/sbc/settings/set
 */
class SettingsController extends ApiMutableModelControllerBase
{
    protected static $internalModelName = 'sbc';
    protected static $internalModelClass = 'OPNsense\SBC\SBC';

    /* Trunks (FR-SBC-TRK-0001): /api/sbc/settings/{search,get,add,set,del,toggle}_trunk */

    public function searchTrunkAction()
    {
        return $this->searchBase('trunks.trunk', null, 'description');
    }

    public function getTrunkAction($uuid = null)
    {
        return $this->getBase('trunk', 'trunks.trunk', $uuid);
    }

    public function addTrunkAction()
    {
        return $this->addBase('trunk', 'trunks.trunk');
    }

    public function setTrunkAction($uuid)
    {
        return $this->setBase('trunk', 'trunks.trunk', $uuid);
    }

    public function delTrunkAction($uuid)
    {
        return $this->delBase('trunks.trunk', $uuid);
    }

    public function toggleTrunkAction($uuid, $enabled = null)
    {
        return $this->toggleBase('trunks.trunk', $uuid, $enabled);
    }
}
