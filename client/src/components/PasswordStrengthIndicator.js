import React from 'react';
import { Box, Typography, LinearProgress } from '@mui/material';

const PasswordStrengthIndicator = ({ password }) => {
  const calculateStrength = (pwd) => {
    let strength = 0;
    const checks = [
      pwd.length >= 8,
      /[a-z]/.test(pwd),
      /[A-Z]/.test(pwd),
      /[0-9]/.test(pwd),
      /[^A-Za-z0-9]/.test(pwd)
    ];
    
    strength = checks.filter(Boolean).length;
    return strength;
  };

  const getStrengthLabel = (strength) => {
    switch (strength) {
      case 0:
      case 1:
        return { label: 'Weak', color: 'error' };
      case 2:
      case 3:
        return { label: 'Medium', color: 'warning' };
      case 4:
      case 5:
        return { label: 'Strong', color: 'success' };
      default:
        return { label: 'Weak', color: 'error' };
    }
  };

  const strength = calculateStrength(password);
  const { label, color } = getStrengthLabel(strength);
  const value = (strength / 5) * 100;

  if (!password) return null;

  return (
    <Box sx={{ mt: 1 }}>
      <Box sx={{ display: 'flex', justifyContent: 'space-between', mb: 0.5 }}>
        <Typography variant="caption" color="text.secondary">
          Password Strength
        </Typography>
        <Typography variant="caption" color={`${color}.main`}>
          {label}
        </Typography>
      </Box>
      <LinearProgress
        variant="determinate"
        value={value}
        color={color}
        sx={{ height: 6, borderRadius: 3 }}
      />
      <Box sx={{ mt: 1 }}>
        <Typography variant="caption" color="text.secondary" component="div">
          Password should contain:
        </Typography>
        <Typography
          variant="caption"
          color={password.length >= 8 ? 'success.main' : 'text.secondary'}
          component="div"
        >
          • At least 8 characters
        </Typography>
        <Typography
          variant="caption"
          color={/[a-z]/.test(password) && /[A-Z]/.test(password) ? 'success.main' : 'text.secondary'}
          component="div"
        >
          • Upper and lowercase letters
        </Typography>
        <Typography
          variant="caption"
          color={/[0-9]/.test(password) ? 'success.main' : 'text.secondary'}
          component="div"
        >
          • At least one number
        </Typography>
        <Typography
          variant="caption"
          color={/[^A-Za-z0-9]/.test(password) ? 'success.main' : 'text.secondary'}
          component="div"
        >
          • At least one special character
        </Typography>
      </Box>
    </Box>
  );
};

export default PasswordStrengthIndicator;