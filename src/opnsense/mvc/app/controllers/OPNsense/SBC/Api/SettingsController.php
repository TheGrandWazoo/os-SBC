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
use OPNsense\Core\Backend;
use OPNsense\Core\Config;

/**
 * /api/sbc/settings/get and /api/sbc/settings/set
 */
class SettingsController extends ApiMutableModelControllerBase
{
    protected static $internalModelName = 'sbc';
    protected static $internalModelClass = 'OPNsense\SBC\SBC';

    /**
     * The model's checks, plus one that only an admin's save makes: an
     * enabled trunk needs the carrier LAN address (ADR-SBC-0022 point 7).
     * It is not in the model because OPNsense's migrations save the model
     * as well, and an install upgraded from the trunk port has enabled
     * trunks and no address yet: the save was refused and the settings
     * stayed on the old version (#186). setAction (the settings form) and
     * the trunk dialog's add and set all come through here.
     */
    protected function validate($node = null, $prefix = null, $validateFullModel = false)
    {
        $result = parent::validate($node, $prefix, $validateFullModel);
        $mdl = $this->getModel();
        if ((string)$mdl->pbx->carrier_address !== '') {
            return $result;
        }
        if ($node === null) {
            foreach ($mdl->trunks->trunk->iterateItems() as $trunk) {
                if ((string)$trunk->enabled === '1') {
                    $field = static::$internalModelName . '.pbx.carrier_address';
                    return $this->addValidation($result, $field, gettext(
                        'Enabled trunks need a carrier LAN address: carrier calls reach the PBX from it.'
                    ));
                }
            }
        } elseif ($prefix === 'trunk' && (string)$node->enabled === '1') {
            $message = gettext('Set the carrier LAN address under General, PBX, before enabling a trunk.');
            return $this->addValidation($result, 'trunk.enabled', $message);
        }
        return $result;
    }

    /**
     * One more message in validate()'s result, in the shape the forms read.
     */
    private function addValidation(array $result, $field, $message)
    {
        $result['result'] = 'failed';
        $result['validations'] = $result['validations'] ?? [];
        if (empty($result['validations'][$field])) {
            $result['validations'][$field] = $message;
        } else {
            $result['validations'][$field] = array_merge((array)$result['validations'][$field], [$message]);
        }
        return $result;
    }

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
        return $this->addBase('trunk', 'trunks.trunk', $this->trunkOverlay());
    }

    public function setTrunkAction($uuid)
    {
        return $this->setBase('trunk', 'trunks.trunk', $uuid, $this->trunkOverlay());
    }

    /**
     * Normalise the inbound networks list before validation: the tokenized
     * input can submit empty entries or stray spaces, which the network
     * field rejects as a whole ("34.210.91.112/28,34.226.36.32/28" was
     * refused on the first real install, #26).
     *
     * @return array|null overlay for setBase/addBase
     */
    private function trunkOverlay()
    {
        $post = $this->request->getPost('trunk');
        if (!is_array($post) || !array_key_exists('inbound_networks', $post)) {
            return null;
        }
        $value = $post['inbound_networks'];
        $value = is_array($value) ? implode(',', $value) : (string)$value;
        $entries = array_filter(array_map('trim', preg_split('/[\s,]+/', $value)), 'strlen');

        return ['inbound_networks' => implode(',', array_unique($entries))];
    }

    public function delTrunkAction($uuid)
    {
        return $this->delBase('trunks.trunk', $uuid);
    }

    public function toggleTrunkAction($uuid, $enabled = null)
    {
        return $this->toggleBase('trunks.trunk', $uuid, $enabled);
    }

    /**
     * Kill switch (FR-SBC-SEC-0014, DES-SBC-0004 section 6):
     * POST /api/sbc/settings/outbound_block with state=on or state=off.
     *
     * Saves the setting, so it holds after a restart and the audit log
     * records who changed it, then has configd apply it to the running
     * Kamailio at once (outbound.py), which also logs the alert. Under the
     * full Services: SBC ACL only; the read-only live ACL does not reach it.
     *
     * @return array status, the state, and whether Kamailio took it
     */
    public function outboundBlockAction()
    {
        if (!$this->request->isPost()) {
            return ['status' => 'failed', 'message' => 'POST required'];
        }
        $state = $this->request->getPost('state');
        if ($state !== 'on' && $state !== 'off') {
            return ['status' => 'failed', 'message' => 'state must be on or off'];
        }
        Config::getInstance()->lock();
        $this->getModel()->general->outbound_block->setValue($state === 'on' ? '1' : '0');
        $this->setSaveAuditMessage('SBC outbound kill switch turned ' . $state);
        $this->save(false, true);
        $output = (new Backend())->configdpRun('sbc outbound', [$state]);
        $data = json_decode((string)$output, true);
        if (!is_array($data) || !isset($data['applied'])) {
            return ['status' => 'ok', 'outbound_block' => $state, 'applied' => false];
        }
        return ['status' => 'ok', 'outbound_block' => $state, 'applied' => $data['applied'] === true];
    }
}
