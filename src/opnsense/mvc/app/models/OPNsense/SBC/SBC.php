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

use OPNsense\Base\BaseModel;
use OPNsense\Base\Messages\Message;
use OPNsense\Core\Config;

/**
 * Session Border Controller settings (PRD-SBC-0001).
 */
class SBC extends BaseModel
{
    /**
     * Cross-field checks the field types cannot express on their own.
     */
    public function performValidation($validateFullModel = false)
    {
        $messages = parent::performValidation($validateFullModel);
        $general = $this->general;

        $rangeChanged = $general->rtp_port_min->isFieldChanged() || $general->rtp_port_max->isFieldChanged();
        if (
            ($validateFullModel || $rangeChanged) &&
            (int)(string)$general->rtp_port_min >= (int)(string)$general->rtp_port_max
        ) {
            $messages->appendMessage(new Message(
                gettext('The first media port must be lower than the last.'),
                $general->rtp_port_min->__reference
            ));
        }

        // The carrier media relay is a second rtpproxy with its own range
        // (ADR-SBC-0020); the two relays must never share a port.
        $carrierMin = (int)(string)$general->carrier_rtp_port_min;
        $carrierMax = (int)(string)$general->carrier_rtp_port_max;
        $carrierChanged = $general->carrier_rtp_port_min->isFieldChanged() ||
            $general->carrier_rtp_port_max->isFieldChanged();
        if (($validateFullModel || $carrierChanged) && $carrierMin >= $carrierMax) {
            $messages->appendMessage(new Message(
                gettext('The first carrier media port must be lower than the last.'),
                $general->carrier_rtp_port_min->__reference
            ));
        }
        if (
            ($validateFullModel || $carrierChanged || $rangeChanged) &&
            $carrierMin <= (int)(string)$general->rtp_port_max &&
            (int)(string)$general->rtp_port_min <= $carrierMax
        ) {
            $messages->appendMessage(new Message(
                gettext('The carrier media range must not overlap the media range.'),
                $general->carrier_rtp_port_min->__reference
            ));
        }
        $sipPort = (int)(string)$general->sip_port;
        if (
            ($validateFullModel || $carrierChanged || $general->sip_port->isFieldChanged()) &&
            $carrierMin <= $sipPort && $sipPort <= $carrierMax
        ) {
            $messages->appendMessage(new Message(
                gettext('The carrier media range must not include the SIP port.'),
                $general->carrier_rtp_port_min->__reference
            ));
        }

        if (
            ($validateFullModel || $general->external_interface->isFieldChanged() ||
                $general->internal_interface->isFieldChanged()) &&
            (string)$general->external_interface === (string)$general->internal_interface
        ) {
            $messages->appendMessage(new Message(
                gettext('The external and internal interfaces must be different.'),
                $general->internal_interface->__reference
            ));
        }

        $pbx = $this->pbx;

        if (
            ($validateFullModel || $general->enabled->isFieldChanged() || $pbx->address->isFieldChanged()) &&
            (string)$general->enabled === '1' && (string)$pbx->address === ''
        ) {
            $messages->appendMessage(new Message(
                gettext('Enter the PBX address; the SBC sends every call from the internet there.'),
                $pbx->address->__reference
            ));
        }

        // Carrier calls reach the PBX from the carrier LAN address, a
        // virtual IP on the internal interface (ADR-SBC-0022 point 1).
        $carrier = (string)$pbx->carrier_address;
        $carrierAddressChanged = $pbx->carrier_address->isFieldChanged();
        if (
            $carrier !== '' &&
            ($validateFullModel || $carrierAddressChanged || $general->internal_interface->isFieldChanged())
        ) {
            $vip = $this->virtualIp($carrier);
            if (filter_var($carrier, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) === false) {
                $messages->appendMessage(new Message(
                    gettext('The carrier LAN address must be an IPv4 address.'),
                    $pbx->carrier_address->__reference
                ));
            } elseif ($vip === null || (string)$vip->interface !== (string)$general->internal_interface) {
                $messages->appendMessage(new Message(
                    gettext('Choose a virtual IP on the internal interface as the carrier LAN address.'),
                    $pbx->carrier_address->__reference
                ));
            }
        }

        // On an HA pair the SBC uses CARP VIPs the admin picks (ADR-SBC-0023
        // point 2), each on its own interface, as for the carrier LAN address.
        $this->checkChosenAddress(
            $messages,
            $general->external_address,
            $general->external_interface,
            gettext('Choose a virtual IP on the external interface as the external address.'),
            $validateFullModel
        );
        $this->checkChosenAddress(
            $messages,
            $general->lan_address,
            $general->internal_interface,
            gettext('Choose a virtual IP on the internal interface as the LAN address.'),
            $validateFullModel
        );
        $lan = (string)$general->lan_address;
        if (
            $lan !== '' && $lan === $carrier &&
            ($validateFullModel || $general->lan_address->isFieldChanged() || $carrierAddressChanged)
        ) {
            $messages->appendMessage(new Message(
                gettext('The LAN address and the carrier LAN address must be different.'),
                $general->lan_address->__reference
            ));
        }

        // SIP over TLS (ADR-SBC-0021 D-1): its own port, and a certificate
        // with a private key while it is on.
        $tlsOn = (string)$general->tls_enabled === '1';
        $tlsPort = (string)$general->tls_port;
        $tlsChanged = $general->tls_enabled->isFieldChanged() || $general->tls_port->isFieldChanged() ||
            $general->tls_certificate->isFieldChanged();
        if (
            $tlsOn && ($validateFullModel || $tlsChanged || $general->sip_port->isFieldChanged() ||
            $rangeChanged || $carrierChanged)
        ) {
            $port = (int)$tlsPort;
            if ($tlsPort === (string)$general->sip_port) {
                $messages->appendMessage(new Message(
                    gettext('The TLS port must differ from the SIP port.'),
                    $general->tls_port->__reference
                ));
            } elseif (
                ((int)(string)$general->rtp_port_min <= $port && $port <= (int)(string)$general->rtp_port_max) ||
                ($carrierMin <= $port && $port <= $carrierMax)
            ) {
                $messages->appendMessage(new Message(
                    gettext('The TLS port must be outside the media ranges.'),
                    $general->tls_port->__reference
                ));
            }
        }
        if (($validateFullModel || $tlsChanged) && $tlsOn) {
            $cert = $this->certificate((string)$general->tls_certificate);
            if ($cert === null) {
                $messages->appendMessage(new Message(
                    gettext('Choose the certificate the SBC shows to phones and carriers over TLS.'),
                    $general->tls_certificate->__reference
                ));
            } elseif (empty((string)$cert->prv)) {
                $messages->appendMessage(new Message(
                    gettext('This certificate has no private key in System > Trust; choose one that has.'),
                    $general->tls_certificate->__reference
                ));
            }
        }

        $lan = $this->internalNetwork();
        $tlsTrunks = [];
        // "An enabled trunk needs a carrier LAN address" (ADR-SBC-0022
        // point 7) is not checked here but in the settings controller, on
        // the admin's saves only: OPNsense's migrations save the model too,
        // and an upgraded install has trunks and no address yet (#186).
        foreach ($this->trunks->trunk->iterateItems() as $trunk) {
            // A TLS trunk needs the TLS listener, and two TLS trunks on the
            // same address and port would share one connection and one
            // certificate check in Kamailio (ADR-SBC-0021 D-7).
            if ((string)$trunk->transport === 'tls' && (string)$trunk->enabled === '1') {
                if (!$tlsOn) {
                    $messages->appendMessage(new Message(
                        gettext('Turn on SIP over TLS under General before using TLS for a trunk.'),
                        $trunk->transport->__reference
                    ));
                }
                $key = strtolower((string)$trunk->address) . ':' .
                    ((string)$trunk->port === '' ? '5061' : (string)$trunk->port);
                if (isset($tlsTrunks[$key])) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext('Another TLS trunk already uses %s; TLS trunks need different addresses or ports.'),
                            $key
                        ),
                        $trunk->address->__reference
                    ));
                }
                $tlsTrunks[$key] = true;
            }

            // Carrier calls arrive from the internet. A trunk network inside
            // the LAN would let any LAN host pass as the carrier (THR-SBC-0002).
            if ($lan !== null) {
                foreach ($trunk->inbound_networks->getValues() as $network) {
                    if ($this->networksOverlap($network, $lan)) {
                        $messages->appendMessage(new Message(
                            sprintf(
                                gettext('%s overlaps the internal network %s; carrier calls come from the internet.'),
                                $network,
                                $lan
                            ),
                            $trunk->inbound_networks->__reference
                        ));
                        break;
                    }
                }
            }

            // Media networks open the carrier media range to these sources
            // and let the first packet from them take the call's audio
            // (ADR-SBC-0020), so they must be outside the LAN and narrow.
            foreach ($trunk->media_networks->getValues() as $network) {
                $parts = explode('/', $network);
                if (isset($parts[1]) && (int)$parts[1] < 16) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext('%s is too wide; list the carrier\'s media networks, /16 or narrower.'),
                            $network
                        ),
                        $trunk->media_networks->__reference
                    ));
                    break;
                }
                if ($lan !== null && $this->networksOverlap($network, $lan)) {
                    $messages->appendMessage(new Message(
                        sprintf(
                            gettext('%s overlaps the internal network %s; carrier media comes from the internet.'),
                            $network,
                            $lan
                        ),
                        $trunk->media_networks->__reference
                    ));
                    break;
                }
            }

            // Inbound trunk traffic is matched on the source IP, so a trunk
            // given by name needs its networks spelled out (DES-SBC-0001 4.4).
            $isIp = filter_var((string)$trunk->address, FILTER_VALIDATE_IP) !== false;
            if (!$isIp && (string)$trunk->inbound_networks === '') {
                $messages->appendMessage(new Message(
                    gettext('A trunk given by hostname needs the networks its calls come from.'),
                    $trunk->inbound_networks->__reference
                ));
            }

            // Longest prefix wins between the two lists, so the same prefix
            // in both has no defined meaning (DES-SBC-0004 section 3).
            $split = function ($value) {
                return array_filter(array_map('trim', explode(',', (string)$value)), 'strlen');
            };
            // Business hours can't run past midnight (RES-SBC-0008 F-3).
            // "HH:MM" strings of equal length compare in time order.
            if ((string)$trunk->hours_end <= (string)$trunk->hours_start) {
                $messages->appendMessage(new Message(
                    gettext('Business hours must end after they start, on the same day.'),
                    $trunk->hours_end->__reference
                ));
            }

            $both = array_intersect($split($trunk->allowed_prefixes), $split($trunk->denied_prefixes));
            if (!empty($both)) {
                $messages->appendMessage(new Message(
                    sprintf(
                        gettext('%s is in both the allowed and the denied prefixes; keep it in one.'),
                        implode(', ', $both)
                    ),
                    $trunk->denied_prefixes->__reference
                ));
            }
        }

        return $messages;
    }

    /**
     * A chosen address, when set, must be an IPv4 virtual IP on the given
     * interface. Checked when either changes, or on a full validation.
     */
    private function checkChosenAddress($messages, $field, $interface, $wrongInterface, $validateFullModel)
    {
        $address = (string)$field;
        if ($address === '' || !($validateFullModel || $field->isFieldChanged() || $interface->isFieldChanged())) {
            return;
        }
        if (filter_var($address, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) === false) {
            $messages->appendMessage(new Message(gettext('Choose an IPv4 virtual IP.'), $field->__reference));
            return;
        }
        $vip = $this->virtualIp($address);
        if ($vip === null || (string)$vip->interface !== (string)$interface) {
            $messages->appendMessage(new Message($wrongInterface, $field->__reference));
        }
    }

    /**
     * The virtual IP (Interfaces > Virtual IPs) with this address, or null.
     */
    private function virtualIp($address)
    {
        $config = Config::getInstance()->object();
        if (!empty($config->virtualip) && !empty($config->virtualip->vip)) {
            foreach ($config->virtualip->vip as $vip) {
                if ((string)$vip->subnet === $address) {
                    return $vip;
                }
            }
        }
        return null;
    }

    /**
     * The certificate with this refid in System > Trust, or null.
     */
    private function certificate($refid)
    {
        if ($refid === '') {
            return null;
        }
        $config = Config::getInstance()->object();
        if (isset($config->cert)) {
            foreach ($config->cert as $cert) {
                if ((string)$cert->refid === $refid) {
                    return $cert;
                }
            }
        }
        return null;
    }

    /**
     * IPv4 network of the internal interface when it has a static address,
     * e.g. "192.168.69.0/24"; null when it is unknown (DHCP, missing).
     */
    private function internalNetwork()
    {
        $ifname = (string)$this->general->internal_interface;
        $config = Config::getInstance()->object();
        if ($ifname === '' || empty($config->interfaces->$ifname)) {
            return null;
        }
        $address = (string)$config->interfaces->$ifname->ipaddr;
        $bits = (string)$config->interfaces->$ifname->subnet;
        if (filter_var($address, FILTER_VALIDATE_IP, FILTER_FLAG_IPV4) === false || !ctype_digit($bits)) {
            return null;
        }
        $mask = $bits === '0' ? 0 : (-1 << (32 - (int)$bits)) & 0xffffffff;

        return long2ip(ip2long($address) & $mask) . '/' . $bits;
    }

    /**
     * Whether two IPv4 networks or addresses (CIDR optional) overlap.
     */
    private function networksOverlap($a, $b)
    {
        $range = function ($cidr) {
            $parts = explode('/', $cidr);
            $start = ip2long($parts[0]);
            if ($start === false) {
                return null;
            }
            $bits = isset($parts[1]) ? (int)$parts[1] : 32;
            $mask = $bits === 0 ? 0 : (-1 << (32 - $bits)) & 0xffffffff;
            $start &= $mask;
            return [$start, $start | (~$mask & 0xffffffff)];
        };
        $ra = $range($a);
        $rb = $range($b);
        if ($ra === null || $rb === null) {
            return false;
        }

        return $ra[0] <= $rb[1] && $rb[0] <= $ra[1];
    }
}
