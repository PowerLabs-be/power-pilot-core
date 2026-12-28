"""Adds the integration without questions."""

from homeassistant.config_entries import ConfigFlow


class ThrowawayFlow(ConfigFlow, domain="throwaway"):
    """The only step."""

    async def async_step_user(self, user_input=None):
        """Ask to confirm."""
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(title="Throwaway", data={})
